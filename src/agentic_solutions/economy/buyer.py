"""The buyer: one code path for the stand-in and the live seller.

It turns each step of an x402 purchase into a `seq` event for the sequence diagram,
and a `wallet` event for the balance panel. Only the seller URL and the transport
differ between offline and live. Events never carry the key or the raw signature.
"""

from __future__ import annotations

import json
from collections.abc import Callable

import httpx

from .wallet import Wallet
from .x402 import (
    Quote,
    X402Error,
    decode_payment_response,
    encode_payment_signature,
    parse_payment_required,
    select_requirement,
)

Emit = Callable[[dict], None]

_NO_PAYMENT = "No payment was taken."


def _usd(x: float) -> str:
    return f"${x:.3f}"


def _seq(emit: Emit, src: str, dst: str, label: str, kind: str, detail: str | None = None) -> None:
    emit({"type": "seq", "from": src, "to": dst, "label": label, "kind": kind, "detail": detail})


def _pretty(data: dict) -> str:
    return json.dumps(data, indent=2, sort_keys=True)


def _scrub(payload: dict) -> dict:
    """The payment payload with the signature replaced, safe to show."""
    shown = json.loads(json.dumps(payload))
    inner = shown.get("payload")
    if isinstance(inner, dict) and "signature" in inner:
        inner["signature"] = "<signature>"
    return shown


def _facts(resp: httpx.Response) -> dict | None:
    """The company facts: the `data` object of the seller's reply (the receipt is left out)."""
    try:
        body = resp.json()
    except ValueError:
        return None
    if not isinstance(body, dict):
        return None
    data = body.get("data")
    return data if isinstance(data, dict) else body


class Buyer:
    def __init__(self, seller_url: str, http: httpx.AsyncClient, wallet: Wallet, simulated: bool):
        self.seller_url = seller_url
        self.http = http
        self.wallet = wallet
        self.simulated = simulated

    async def _quote(self, ticker: str) -> tuple[Quote | None, str | None, httpx.Response | None]:
        try:
            resp = await self.http.get(self.seller_url, params={"ticker": ticker})
        except httpx.HTTPError:
            return None, "The service did not answer.", None
        if resp.status_code != 402:
            return None, f"The service answered {resp.status_code} instead of a price.", resp
        header = resp.headers.get("PAYMENT-REQUIRED")
        if header is None:
            return None, "The service sent no PAYMENT-REQUIRED header.", resp
        try:
            return parse_payment_required(header), None, resp
        except X402Error as exc:
            return None, f"The service sent an unusable price: {exc}.", resp

    async def get_price(self, ticker: str, emit: Emit) -> dict:
        _seq(emit, "tools", "seller", f"GET company-facts?ticker={ticker}", "call")
        quote, error, resp = await self._quote(ticker)
        if quote is None:
            _seq(emit, "seller", "tools", str(resp.status_code) if resp else "network error", "return")
            return {"error": error}
        req = select_requirement(quote) or quote.requirements[0]
        network = "Base Sepolia" if req.network == "eip155:84532" else req.network
        _seq(
            emit, "seller", "tools",
            f"402 · {_usd(req.amount_usd)} USDC · {network}", "return",
            _pretty(quote.raw),
        )
        return {
            "ticker": ticker,
            "price_usd": req.amount_usd,
            "network": req.network,
            "asset": req.asset,
            "pay_to": req.pay_to,
        }

    def _facilitator_rows(self, emit: Emit, settlement_raw: dict, tx: str) -> None:
        steps = settlement_raw.get("standin_steps") if self.simulated else None
        if isinstance(steps, list) and steps:
            for s in steps:
                _seq(emit, s["from"], s["to"], s["label"], s["kind"])
            return
        short = f"tx {tx[:10]}…"
        for src, dst, label in (
            ("seller", "facilitator", "POST /verify"),
            ("facilitator", "seller", "valid"),
            ("seller", "facilitator", "POST /settle"),
            ("facilitator", "chain", "transferWithAuthorization"),
            ("chain", "facilitator", short),
            ("facilitator", "seller", "settled"),
        ):
            _seq(emit, src, dst, label, "reported")

    async def buy(
        self, ticker: str, max_price_usd: float, spent_chat_usd: float, thread_id: str, emit: Emit
    ) -> dict:
        def result(status: str, message: str, facts=None, payment=None) -> dict:
            return {"status": status, "facts": facts, "payment": payment, "message": message}

        quote, error, _ = await self._quote(ticker)
        if quote is None:
            return result("failed", f"{error} {_NO_PAYMENT}")

        req, refusal = self.wallet.check(quote, max_price_usd, spent_chat_usd)
        price = _usd((select_requirement(quote) or quote.requirements[0]).amount_usd)
        _seq(emit, "tools", "wallet", f"authorise {price}", "call")
        if refusal is not None:
            _seq(emit, "wallet", "wallet", f"policy ✗ {refusal}", "note")
            return result("refused", refusal)
        amount = _usd(req.amount_usd)
        _seq(
            emit, "wallet", "wallet",
            f"policy ✓ {amount} within {_usd(self.wallet.policy.per_call_usd)} per call, "
            f"{_usd(self.wallet.policy.per_chat_usd)} per chat",
            "note",
        )

        payload = self.wallet.sign(quote, req)
        _seq(emit, "wallet", "tools", "signed authorisation (EIP-3009)", "return", _pretty(_scrub(payload)))

        _seq(emit, "tools", "seller", "GET … + PAYMENT-SIGNATURE", "call",
             "PAYMENT-SIGNATURE (decoded):\n" + _pretty(_scrub(payload)))
        try:
            resp = await self.http.get(
                self.seller_url,
                params={"ticker": ticker},
                headers={"PAYMENT-SIGNATURE": encode_payment_signature(payload)},
            )
        except httpx.HTTPError:
            # The facilitator may already have settled, so the outcome is unknown.
            _seq(emit, "seller", "tools", "no answer (network error)", "return")
            return result(
                "failed",
                "The service did not answer. The payment may have been taken; "
                "check the wallet balance.",
            )
        header = resp.headers.get("PAYMENT-RESPONSE")
        settlement = None
        if resp.status_code == 200 and header is not None:
            try:
                settlement = decode_payment_response(header)
            except X402Error:
                settlement = None
        if settlement is None or not settlement.success or not settlement.tx:
            _seq(emit, "seller", "tools", f"{resp.status_code} · payment not completed", "return")
            return result("failed", f"The payment did not complete (HTTP {resp.status_code}). {_NO_PAYMENT}")

        self._facilitator_rows(emit, settlement.raw, settlement.tx)
        shown = {k: v for k, v in settlement.raw.items() if k != "standin_steps"}
        _seq(
            emit, "seller", "tools",
            f"200 · company facts + PAYMENT-RESPONSE (tx {settlement.tx[:10]}…)", "return",
            _pretty(shown),
        )

        _seq(emit, "tools", "wallet", "record spend", "call")
        self.wallet.ledger.record(
            thread_id, ticker, req.amount, settlement.tx, req.network, self.simulated
        )
        try:
            balance = await self.wallet.balance.read()
        except Exception:
            balance = None  # the payment is settled and recorded: a balance error must not undo that
        policy = self.wallet.policy
        emit({
            "type": "wallet",
            "address": self.wallet.address,
            "balance_usdc": balance,
            "change_usdc": -req.amount_usd,
            "ticker": ticker,
            "tx": settlement.tx,
            "simulated": self.simulated,
            "spent_chat_usdc": spent_chat_usd + req.amount_usd,
            "spent_today_usdc": self.wallet.ledger.spent_today_usd(self.simulated),
            "policy": {
                "per_call": policy.per_call_usd,
                "per_chat": policy.per_chat_usd,
                "per_day": policy.per_day_usd,
            },
        })
        return result(
            "bought",
            f"Paid {amount} in test USDC on Base Sepolia for {ticker} company facts.",
            facts=_facts(resp),
            payment={
                "amount_usd": req.amount_usd,
                "tx": settlement.tx,
                "network": req.network,
                "simulated": self.simulated,
            },
        )

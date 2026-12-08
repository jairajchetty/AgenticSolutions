"""In-process stand-in for the SEC seller and its x402 facilitator (offline mode).

The buyer code path is the same as live; only the transport differs. The facilitator
here really verifies the EIP-3009 TransferWithAuthorization signature, but nothing
touches a chain: settling just debits the simulated balance.
"""

from __future__ import annotations

import base64
import json
import time

from eth_account import Account
from eth_account.messages import encode_typed_data
from eth_utils import keccak
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .wallet import SimulatedBalance
from .x402 import BASE_SEPOLIA, USDC_BASE_SEPOLIA, USDC_DECIMALS

_CHAIN_ID = 84532
_TYPES = {
    "TransferWithAuthorization": [
        {"name": "from", "type": "address"},
        {"name": "to", "type": "address"},
        {"name": "value", "type": "uint256"},
        {"name": "validAfter", "type": "uint256"},
        {"name": "validBefore", "type": "uint256"},
        {"name": "nonce", "type": "bytes32"},
    ]
}
_INVALID = {"error": "invalid payment"}


def _b64(data: dict) -> str:
    return base64.b64encode(json.dumps(data).encode()).decode()


def _verify(wire: dict, pay_to: str, price_atomic: int) -> tuple[str, bytes] | None:
    """The payer address and signature bytes if the payment is valid, else None."""
    if not isinstance(wire, dict) or not isinstance(wire.get("payload"), dict):
        return None
    auth = wire["payload"].get("authorization")
    sig_hex = wire["payload"].get("signature")
    if not isinstance(auth, dict) or not isinstance(sig_hex, str):
        return None
    sig = bytes.fromhex(sig_hex.removeprefix("0x"))
    nonce = bytes.fromhex(str(auth["nonce"]).removeprefix("0x"))
    message = {
        "from": auth["from"],
        "to": auth["to"],
        "value": int(auth["value"]),
        "validAfter": int(auth["validAfter"]),
        "validBefore": int(auth["validBefore"]),
        "nonce": nonce,
    }
    signable = encode_typed_data(
        domain_data={
            "name": "USDC",
            "version": "2",
            "chainId": _CHAIN_ID,
            "verifyingContract": USDC_BASE_SEPOLIA,
        },
        message_types=_TYPES,
        message_data=message,
    )
    signer = Account.recover_message(signable, signature=sig)
    if (
        signer.lower() != str(auth["from"]).lower()
        or str(auth["to"]).lower() != pay_to.lower()
        or message["value"] < price_atomic
        or message["validBefore"] <= time.time()
    ):
        return None
    return signer, sig


def build_standin(
    facts: dict[str, dict], pay_to: str, balance: SimulatedBalance, price_atomic: int = 3000
) -> FastAPI:
    app = FastAPI()

    @app.get("/v1/sec/company-facts")
    async def company_facts(request: Request, ticker: str = ""):
        row = facts.get(ticker.upper())
        if row is None:
            return JSONResponse({"error": "unknown ticker"}, status_code=404)

        header = request.headers.get("PAYMENT-SIGNATURE")
        if header is None:
            quote = {
                "x402Version": 2,
                "resource": {"url": str(request.url)},
                "accepts": [
                    {
                        "scheme": "exact",
                        "network": BASE_SEPOLIA,
                        "asset": USDC_BASE_SEPOLIA,
                        "amount": str(price_atomic),
                        "payTo": pay_to,
                        "maxTimeoutSeconds": 600,
                        "extra": {"name": "USDC", "version": "2"},
                    }
                ],
            }
            return JSONResponse(
                {}, status_code=402, headers={"PAYMENT-REQUIRED": _b64(quote)}
            )

        try:
            verified = _verify(
                json.loads(base64.b64decode(header.strip(), validate=True)), pay_to, price_atomic
            )
        except Exception:  # any malformed payment is a 402, never a 500
            verified = None
        if verified is None:
            return JSONResponse(_INVALID, status_code=402)

        payer, sig = verified
        balance.spend(price_atomic / 10**USDC_DECIMALS)
        tx = "0x" + keccak(sig).hex()
        steps = [
            ("seller", "facilitator", "POST /verify", "call"),
            ("facilitator", "seller", "valid", "return"),
            ("seller", "facilitator", "POST /settle", "call"),
            ("facilitator", "chain", "transferWithAuthorization", "call"),
            ("chain", "facilitator", f"tx {tx[:10]}…", "return"),
            ("facilitator", "seller", "settled", "return"),
        ]
        settlement = {
            "success": True,
            "transaction": tx,
            "network": BASE_SEPOLIA,
            "payer": payer,
            "standin_steps": [
                {"from": a, "to": b, "label": label, "kind": kind} for a, b, label, kind in steps
            ],
        }
        return JSONResponse(
            {"data": row, "sample": True}, headers={"PAYMENT-RESPONSE": _b64(settlement)}
        )

    return app

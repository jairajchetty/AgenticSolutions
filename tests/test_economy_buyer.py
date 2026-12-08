import base64
import json
from pathlib import Path

import httpx
import pytest

from agentic_solutions.economy.buyer import Buyer
from agentic_solutions.economy.standin import build_standin
from agentic_solutions.economy.wallet import Ledger, Policy, SimulatedBalance, Wallet

pytestmark = pytest.mark.anyio

ROOT = Path(__file__).parent
PAY_TO = "0x3177FA489523ddF60f293898f7Ee5912576f3d9b"
FACTS = json.loads((ROOT.parent / "src/agentic_solutions/economy/sample_facts.json").read_text())
RECORDED = json.loads((ROOT / "fixtures/x402/sec_paid_msft.json").read_text())
PAYMENT_REQUIRED = (ROOT / "fixtures/x402/sec_402_payment_required.txt").read_text().strip()
URL = "http://standin/v1/sec/company-facts"
REFUSAL = "Refused: the price $0.003 is above your limit of $0.001."


class Counting(httpx.AsyncBaseTransport):
    """Wraps a transport and records the requests that carry a payment."""

    def __init__(self, inner):
        self.inner = inner
        self.paid = 0
        self.total = 0

    async def handle_async_request(self, request):
        self.total += 1
        self.paid += "payment-signature" in request.headers
        return await self.inner.handle_async_request(request)


def make(tmp_path, transport, simulated=True):
    balance = SimulatedBalance(start=20.0)
    wallet = Wallet.from_key(
        None,
        policy=Policy(),
        ledger=Ledger(str(tmp_path / "x402.sqlite")),
        balance=balance,
        simulated=simulated,
    )
    return Buyer(URL, httpx.AsyncClient(transport=transport), wallet, simulated), wallet, balance


@pytest.fixture
def standin(tmp_path):
    balance_holder = SimulatedBalance(start=20.0)
    app = build_standin(FACTS, PAY_TO, balance_holder)
    transport = Counting(httpx.ASGITransport(app))
    buyer, wallet, _ = make(tmp_path, transport)
    wallet.balance = balance_holder
    return buyer, wallet, transport


def seqs(events):
    return [e for e in events if e["type"] == "seq"]


async def test_get_price_emits_two_rows(standin):
    buyer, _, _ = standin
    events = []
    price = await buyer.get_price("MSFT", events.append)
    assert price["price_usd"] == 0.003
    assert price["pay_to"] == PAY_TO
    assert [(e["from"], e["to"], e["label"], e["kind"]) for e in events] == [
        ("tools", "seller", "GET company-facts?ticker=MSFT", "call"),
        ("seller", "tools", "402 · $0.003 USDC · Base Sepolia", "return"),
    ]


async def test_buy_offline_full_sequence(standin):
    buyer, wallet, _ = standin
    events = []
    res = await buyer.buy("MSFT", 0.01, 0, "t1", events.append)
    assert res["status"] == "bought"
    assert res["payment"]["simulated"] is True and res["payment"]["amount_usd"] == 0.003
    assert res["facts"]["tickers"] == ["MSFT"]
    assert [(e["from"], e["to"], e["kind"]) for e in seqs(events)] == [
        ("tools", "wallet", "call"),
        ("wallet", "wallet", "note"),
        ("wallet", "tools", "return"),
        ("tools", "seller", "call"),
        ("seller", "facilitator", "call"),
        ("facilitator", "seller", "return"),
        ("seller", "facilitator", "call"),
        ("facilitator", "chain", "call"),
        ("chain", "facilitator", "return"),
        ("facilitator", "seller", "return"),
        ("seller", "tools", "return"),
        ("tools", "wallet", "call"),
    ]
    assert seqs(events)[0]["label"] == "authorise $0.003"
    assert seqs(events)[1]["label"].startswith("policy ✓")
    last = events[-1]
    assert last["type"] == "wallet" and last["change_usdc"] == -0.003
    assert last["balance_usdc"] == pytest.approx(19.997)
    assert last["tx"] == res["payment"]["tx"] and last["simulated"] is True
    assert last["policy"] == {"per_call": 0.01, "per_chat": 0.05, "per_day": 1.0}
    assert wallet.ledger.spent_today_usd(True) == pytest.approx(0.003)
    assert wallet.ledger.spent_today_usd(False) == 0


async def test_buy_refused_signs_nothing_and_requests_nothing_paid(standin):
    buyer, wallet, transport = standin
    events = []
    res = await buyer.buy("MSFT", 0.001, 0, "t1", events.append)
    assert res["status"] == "refused" and res["message"] == REFUSAL
    assert res["facts"] is None and res["payment"] is None
    assert transport.paid == 0
    assert [e["type"] for e in events] == ["seq", "seq"]
    assert events[1]["kind"] == "note" and events[1]["label"] == "policy ✗ " + REFUSAL
    assert wallet.ledger.spent_today_usd(True) == 0


def replay(paid_status=200, paid_headers=None):
    def handler(request: httpx.Request) -> httpx.Response:
        if "payment-signature" not in request.headers:
            return httpx.Response(402, headers={"PAYMENT-REQUIRED": PAYMENT_REQUIRED}, json={})
        headers = {"PAYMENT-RESPONSE": RECORDED["payment_response_header"]} if paid_headers is None else paid_headers
        body = {"data": RECORDED["facts"], "receipt": RECORDED["receipt"]} if paid_status == 200 else {}
        return httpx.Response(paid_status, headers=headers, json=body)

    return httpx.MockTransport(handler)


async def test_live_rows_are_reported(tmp_path):
    buyer, wallet, _ = make(tmp_path, replay(), simulated=False)
    wallet.balance = SimulatedBalance(start=20.0)
    events = []
    res = await buyer.buy("MSFT", 0.01, 0, "t1", events.append)
    assert res["status"] == "bought" and res["payment"]["simulated"] is False
    assert res["payment"]["tx"] == RECORDED["settlement"]["transaction"]
    rows = [e for e in seqs(events) if e["kind"] == "reported"]
    assert [(e["from"], e["to"], e["label"].split(" ")[0]) for e in rows] == [
        ("seller", "facilitator", "POST"),
        ("facilitator", "seller", "valid"),
        ("seller", "facilitator", "POST"),
        ("facilitator", "chain", "transferWithAuthorization"),
        ("chain", "facilitator", "tx"),
        ("facilitator", "seller", "settled"),
    ]
    assert events[-1]["tx"] == RECORDED["settlement"]["transaction"]
    assert wallet.ledger.spent_today_usd(False) == pytest.approx(0.003)


async def test_failed_paid_request_records_nothing(tmp_path):
    buyer, wallet, _ = make(tmp_path, replay(paid_status=500, paid_headers={}), simulated=False)
    wallet.balance = SimulatedBalance(start=20.0)
    events = []
    res = await buyer.buy("MSFT", 0.01, 0, "t1", events.append)
    assert res["status"] == "failed" and "No payment was taken." in res["message"]
    assert res["facts"] is None and res["payment"] is None
    assert all(e["type"] == "seq" for e in events)
    assert wallet.ledger.spent_today_usd(False) == 0


async def test_events_never_contain_key_or_signature(tmp_path):
    balance = SimulatedBalance(start=20.0)
    transport = Counting(httpx.ASGITransport(build_standin(FACTS, PAY_TO, balance)))
    buyer, wallet, _ = make(tmp_path, transport)
    wallet.balance = balance
    signatures = []
    inner = wallet.sign

    def spy(quote, req):
        payload = inner(quote, req)
        signatures.append(payload["payload"]["signature"])
        return payload

    wallet.sign = spy
    events = []
    await buyer.get_price("MSFT", events.append)
    await buyer.buy("MSFT", 0.01, 0, "t1", events.append)
    text = json.dumps(events).lower()
    key_hex = wallet._key.removeprefix("0x").lower()
    sig_hex = signatures[0].removeprefix("0x").lower()
    assert key_hex not in text and sig_hex not in text
    assert "<signature>" in text
    blob = base64.b64encode(signatures[0].encode()).decode().lower()
    assert blob not in text


def erroring(on_paid: bool):
    def handler(request: httpx.Request) -> httpx.Response:
        if "payment-signature" in request.headers:
            if on_paid:
                raise httpx.ReadTimeout("timed out", request=request)
        elif not on_paid:
            raise httpx.ConnectError("refused http://secret.example/x", request=request)
        return httpx.Response(402, headers={"PAYMENT-REQUIRED": PAYMENT_REQUIRED}, json={})

    return httpx.MockTransport(handler)


async def test_unpaid_transport_error_is_handled(tmp_path):
    buyer, wallet, _ = make(tmp_path, erroring(on_paid=False), simulated=False)
    events = []
    price = await buyer.get_price("MSFT", events.append)
    assert "error" in price and "secret.example" not in json.dumps([price, events])
    res = await buyer.buy("MSFT", 0.01, 0, "t1", events.append)
    assert res["status"] == "failed" and "No payment was taken." in res["message"]
    assert "secret.example" not in json.dumps([res, events])


async def test_paid_transport_error_is_unconfirmed(tmp_path):
    buyer, wallet, _ = make(tmp_path, erroring(on_paid=True), simulated=False)
    events = []
    res = await buyer.buy("MSFT", 0.01, 0, "t1", events.append)
    assert res["status"] == "failed" and res["payment"] is None and res["facts"] is None
    assert res["message"] == (
        "The service did not answer. The payment may have been taken; check the wallet balance."
    )
    assert "No payment was taken" not in res["message"]
    assert events[-1]["type"] == "seq" and events[-1]["label"] == "no answer (network error)"
    assert (events[-1]["from"], events[-1]["to"]) == ("seller", "tools")
    assert all(e["type"] == "seq" for e in events)
    assert wallet.ledger.spent_today_usd(False) == 0


SEPOLIA_PAYEE = "0x3177FA489523ddF60f293898f7Ee5912576f3d9b"


async def test_get_price_uses_the_base_sepolia_entry_of_the_live_quote(tmp_path):
    buyer, _, _ = make(tmp_path, replay(), simulated=False)
    events = []
    price = await buyer.get_price("MSFT", events.append)
    assert price["network"] == "eip155:84532"
    assert price["pay_to"].lower() == SEPOLIA_PAYEE.lower()
    label = seqs(events)[1]["label"]
    assert "Base Sepolia" in label and "eip155:8453" not in label


async def test_balance_failure_after_payment_keeps_the_purchase(tmp_path):
    class Down:
        async def read(self):
            raise RuntimeError("boom http://secret.example/rpc")

    buyer, wallet, _ = make(tmp_path, replay(), simulated=False)
    wallet.balance = Down()
    events = []
    res = await buyer.buy("MSFT", 0.01, 0, "t1", events.append)
    assert res["status"] == "bought"
    assert wallet.ledger.spent_today_usd(False) == pytest.approx(0.003)
    assert events[-1]["type"] == "wallet" and events[-1]["balance_usdc"] is None
    assert "secret.example" not in json.dumps(events)

import base64
import json
from pathlib import Path

import httpx
import pytest
from eth_account import Account

from agentic_solutions.economy.wallet import (
    ChainBalance,
    Ledger,
    Policy,
    SimulatedBalance,
    Wallet,
)
from agentic_solutions.economy.x402 import BASE_SEPOLIA, parse_payment_required

FIXTURE = Path(__file__).parent / "fixtures" / "x402" / "sec_402_payment_required.txt"


def _quote(amount=None, networks=None):
    raw = json.loads(base64.b64decode(FIXTURE.read_text().strip()))
    if networks is not None:
        raw["accepts"] = [a for a in raw["accepts"] if a["network"] in networks]
    for a in raw["accepts"]:
        if amount is not None and a["network"] == BASE_SEPOLIA:
            a["amount"] = str(amount)
    return parse_payment_required(base64.b64encode(json.dumps(raw).encode()).decode())


@pytest.fixture
def key():
    return Account.create().key.hex()


@pytest.fixture
def ledger(tmp_path):
    return Ledger(str(tmp_path / "sub" / "x402.sqlite"))


@pytest.fixture
def wallet(key, ledger):
    return Wallet.from_key(
        key, policy=Policy(), ledger=ledger, balance=SimulatedBalance(), simulated=True
    )


def test_network_refusal_lists_networks(wallet):
    quote = _quote(networks={"eip155:8453", "xrpl:0"})
    req, msg = wallet.check(quote, 1, 0.0)
    assert req is None
    assert msg == (
        "Refused: the wallet pays only in test USDC on Base Sepolia, "
        "and this service asked for eip155:8453, xrpl:0."
    )


def test_agent_limit(wallet):
    req, msg = wallet.check(_quote(), 0.002, 0.0)
    assert req is None
    assert msg == "Refused: the price $0.003 is above your limit of $0.002."


def test_per_call_limit(wallet):
    req, msg = wallet.check(_quote(20000), 1, 0.0)
    assert req is None
    assert msg == "Refused: $0.020 is above the wallet's limit of $0.010 per call."


def test_chat_limit_counts_earlier_payments(wallet, monkeypatch):
    def spy(*a, **k):
        raise AssertionError("signer must not be called")

    monkeypatch.setattr(Wallet, "sign", spy)
    req, msg = wallet.check(_quote(), 1, 0.048)
    assert req is None
    assert msg == "Refused: this chat has spent $0.048 of its $0.050 limit."


def test_day_limit(wallet, ledger):
    for _ in range(333):
        ledger.record("t", "AAPL", 3000, None, BASE_SEPOLIA, True)
    req, msg = wallet.check(_quote(), 1, 0.0)
    assert req is None
    assert msg == "Refused: the wallet has spent $0.999 of its $1.000 limit today."


def test_within_policy_returns_requirement(wallet):
    req, msg = wallet.check(_quote(), 0.01, 0.0)
    assert msg is None and req.network == BASE_SEPOLIA and req.amount == 3000


def test_ledger_separates_simulated_and_live(ledger):
    ledger.record("t", "AAPL", 3000, None, BASE_SEPOLIA, True)
    ledger.record("t", "AAPL", 5000, "0xabc", BASE_SEPOLIA, False)
    assert ledger.spent_today_usd(True) == pytest.approx(0.003)
    assert ledger.spent_today_usd(False) == pytest.approx(0.005)


def test_sign_produces_payload_for_base_sepolia(wallet):
    quote = _quote()
    req, _ = wallet.check(quote, 1, 0.0)
    payload = wallet.sign(quote, req)
    assert payload["accepted"]["network"] == BASE_SEPOLIA
    auth = payload["payload"]["authorization"]
    assert auth["from"] == wallet.address
    assert auth["to"] == req.pay_to
    assert payload["x402Version"] == 2


def test_key_never_in_repr_or_payload(key, ledger):
    w = Wallet.from_key(
        key, policy=Policy(), ledger=ledger, balance=SimulatedBalance(), simulated=True
    )
    quote = _quote()
    req, _ = w.check(quote, 1, 0.0)
    payload = w.sign(quote, req)
    bare = key.removeprefix("0x")
    assert bare not in repr(w) and bare not in json.dumps(payload)


def test_from_key_none_generates_account(ledger):
    w = Wallet.from_key(
        None, policy=Policy(), ledger=ledger, balance=SimulatedBalance(), simulated=True
    )
    assert w.address.startswith("0x")


@pytest.mark.anyio
async def test_chain_balance_parses_rpc():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"result": "0x" + format(20_000_000, "064x")})

    bal = ChainBalance("http://rpc", "0x" + "11" * 20, transport=httpx.MockTransport(handler))
    assert await bal.read() == 20.0
    assert seen["body"]["method"] == "eth_call"
    assert seen["body"]["params"][0]["data"].startswith("0x70a08231")


@pytest.mark.anyio
async def test_simulated_balance():
    b = SimulatedBalance(1.0)
    b.spend(0.25)
    assert await b.read() == 0.75


@pytest.mark.anyio
@pytest.mark.parametrize("response", [
    httpx.Response(500, json={}),
    httpx.Response(200, json={"error": {"message": "nope http://secret.example"}}),
])
async def test_chain_balance_errors_are_sanitised(response):
    bal = ChainBalance("http://secret.example/rpc", "0x" + "11" * 20,
                       transport=httpx.MockTransport(lambda r: response))
    with pytest.raises(Exception) as err:
        await bal.read()
    assert "secret.example" not in str(err.value) and "secret.example" not in repr(err.value)

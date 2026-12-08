import json
from pathlib import Path

import httpx
import pytest
from eth_account import Account

from agentic_solutions.economy.standin import build_standin
from agentic_solutions.economy.wallet import Ledger, Policy, SimulatedBalance, Wallet
from agentic_solutions.economy.x402 import (
    BASE_SEPOLIA,
    decode_payment_response,
    encode_payment_signature,
    parse_payment_required,
    select_requirement,
)

pytestmark = pytest.mark.anyio

PAY_TO = "0x3177FA489523ddF60f293898f7Ee5912576f3d9b"
FACTS = json.loads(
    (Path(__file__).parent.parent / "src/agentic_solutions/economy/sample_facts.json").read_text()
)
URL = "/v1/sec/company-facts"


@pytest.fixture
def balance():
    return SimulatedBalance(start=20.0)


@pytest.fixture
def client(balance):
    app = build_standin(FACTS, PAY_TO, balance)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://standin")


@pytest.fixture
def wallet(tmp_path, balance):
    return Wallet.from_key(
        None,
        policy=Policy(),
        ledger=Ledger(str(tmp_path / "x402.sqlite")),
        balance=balance,
        simulated=True,
    )


async def _paid_header(client, wallet, ticker="MSFT"):
    resp = await client.get(URL, params={"ticker": ticker})
    quote = parse_payment_required(resp.headers["PAYMENT-REQUIRED"])
    req = select_requirement(quote)
    return encode_payment_signature(wallet.sign(quote, req))


async def test_unpaid_request_gets_base_sepolia_only_quote(client):
    resp = await client.get(URL, params={"ticker": "MSFT"})
    assert resp.status_code == 402
    quote = parse_payment_required(resp.headers["PAYMENT-REQUIRED"])
    assert len(quote.requirements) == 1
    r = quote.requirements[0]
    assert (r.amount, r.network, r.scheme) == (3000, BASE_SEPOLIA, "exact")
    assert r.pay_to == PAY_TO
    assert r.extra["name"] == "USDC" and r.extra["version"] == "2"


async def test_valid_payment_returns_sample_facts_and_settlement(client, wallet, balance):
    header = await _paid_header(client, wallet)
    resp = await client.get(URL, params={"ticker": "MSFT"}, headers={"PAYMENT-SIGNATURE": header})
    assert resp.status_code == 200
    body = resp.json()
    assert body["sample"] is True and body["data"]["tickers"] == ["MSFT"]
    s = decode_payment_response(resp.headers["PAYMENT-RESPONSE"])
    assert s.success and s.tx.startswith("0x") and len(s.tx) == 66
    assert s.network == BASE_SEPOLIA and s.payer == wallet.address
    assert await balance.read() == pytest.approx(20.0 - 0.003)


async def test_tampered_signature_is_rejected(client, wallet, balance):
    header = await _paid_header(client, wallet)
    import base64

    data = json.loads(base64.b64decode(header))
    sig = data["payload"]["signature"]
    data["payload"]["signature"] = sig[:10] + ("1" if sig[10] != "1" else "2") + sig[11:]
    resp = await client.get(
        URL,
        params={"ticker": "MSFT"},
        headers={"PAYMENT-SIGNATURE": encode_payment_signature(data)},
    )
    assert resp.status_code == 402
    assert resp.json() == {"error": "invalid payment"}
    assert await balance.read() == 20.0


async def test_signature_from_another_payee_or_underpayment_is_rejected(client, wallet, balance):
    import base64

    header = await _paid_header(client, wallet)
    data = json.loads(base64.b64decode(header))
    data["payload"]["authorization"]["value"] = "1"
    resp = await client.get(
        URL,
        params={"ticker": "MSFT"},
        headers={"PAYMENT-SIGNATURE": encode_payment_signature(data)},
    )
    assert resp.status_code == 402
    assert await balance.read() == 20.0


@pytest.mark.parametrize("header", ["not base64!!", "e30=", "W10=", "bnVsbA=="])
async def test_malformed_signature_is_402_not_500(client, header):
    resp = await client.get(URL, params={"ticker": "MSFT"}, headers={"PAYMENT-SIGNATURE": header})
    assert resp.status_code == 402
    assert resp.json() == {"error": "invalid payment"}


async def test_unknown_ticker_is_404_without_payment(client):
    resp = await client.get(URL, params={"ticker": "ZZZZ"})
    assert resp.status_code == 404
    assert resp.json() == {"error": "unknown ticker"}
    assert "PAYMENT-REQUIRED" not in resp.headers


async def test_standin_steps_present(client, wallet):
    header = await _paid_header(client, wallet)
    resp = await client.get(URL, params={"ticker": "AAPL"}, headers={"PAYMENT-SIGNATURE": header})
    steps = decode_payment_response(resp.headers["PAYMENT-RESPONSE"]).raw["standin_steps"]
    labels = [s["label"] for s in steps]
    assert labels[:4] == ["POST /verify", "valid", "POST /settle", "transferWithAuthorization"]
    assert len(steps) == 6
    ids = {"wallet", "seller", "facilitator", "chain"}
    assert all({s["from"], s["to"]} <= ids and s["kind"] in ("call", "return") for s in steps)

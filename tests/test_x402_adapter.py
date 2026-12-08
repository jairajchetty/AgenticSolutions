import base64
import json
from pathlib import Path

import pytest

from agentic_solutions.economy.x402 import (
    BASE_SEPOLIA,
    USDC_BASE_SEPOLIA,
    Settlement,
    X402Error,
    decode_payment_response,
    encode_payment_signature,
    parse_payment_required,
    select_requirement,
)

FIXTURE = Path(__file__).parent / "fixtures" / "x402" / "sec_402_payment_required.txt"


def _b64(obj) -> str:
    return base64.b64encode(json.dumps(obj).encode()).decode()


def _quote():
    return parse_payment_required(FIXTURE.read_text().strip())


def test_parse_real_quote():
    quote = _quote()
    assert quote.x402_version == 2
    match = [r for r in quote.requirements if r.network == BASE_SEPOLIA]
    assert len(match) == 1
    assert match[0].amount == 3000
    assert match[0].amount_usd == 0.003


def test_select_skips_mainnet_first_entry():
    quote = _quote()
    assert quote.requirements[0].network == "eip155:8453"
    chosen = select_requirement(quote)
    assert chosen is not None
    assert chosen.network == BASE_SEPOLIA
    assert chosen.asset.lower() == USDC_BASE_SEPOLIA.lower()


def test_select_none_when_only_mainnet():
    quote = _quote()
    kept = tuple(r for r in quote.requirements if r.network in ("eip155:8453", "xrpl:0"))
    assert select_requirement(type(quote)(2, quote.resource, kept, quote.raw)) is None


@pytest.mark.parametrize("header", ["not-base64", _b64([])])
def test_bad_header_raises(header):
    with pytest.raises(X402Error):
        parse_payment_required(header)


def test_payment_response_round_trip():
    payer = "0x7c" + "0" * 38
    header = _b64({"success": True, "transaction": "0xabc", "network": BASE_SEPOLIA, "payer": payer})
    s = decode_payment_response(header)
    assert (s.success, s.tx, s.network, s.payer) == (True, "0xabc", BASE_SEPOLIA, payer)
    assert isinstance(s, Settlement)


def test_encode_payment_signature_is_base64_json():
    payload = {"x402Version": 2, "payload": {"signature": "0x1"}}
    assert json.loads(base64.b64decode(encode_payment_signature(payload))) == payload


def _entry(**over):
    e = {"scheme": "exact", "network": BASE_SEPOLIA, "asset": USDC_BASE_SEPOLIA,
         "amount": "3000", "payTo": "0x1", "maxTimeoutSeconds": 600}
    e.update(over)
    return e


@pytest.mark.parametrize("amount", ["²", "٣", "3000.5", "-1", "", None, [3]])
def test_non_ascii_or_odd_amount_is_unpayable(amount):
    header = _b64({"x402Version": 2, "accepts": [_entry(amount=amount)]})
    with pytest.raises(X402Error):
        parse_payment_required(header)


def test_unicode_amount_entry_skipped_when_others_valid():
    header = _b64({"x402Version": 2, "accepts": [_entry(amount="²"), _entry()]})
    assert [r.amount for r in parse_payment_required(header).requirements] == [3000]


@pytest.mark.parametrize("timeout", ["abc", [1], {"a": 1}])
def test_bad_timeout_raises_x402_error(timeout):
    header = _b64({"x402Version": 2, "accepts": [_entry(maxTimeoutSeconds=timeout)]})
    with pytest.raises(X402Error):
        parse_payment_required(header)


@pytest.mark.parametrize("version", ["abc", [2], {"v": 2}])
def test_bad_version_raises_x402_error(version):
    header = _b64({"x402Version": version, "accepts": [_entry()]})
    with pytest.raises(X402Error):
        parse_payment_required(header)

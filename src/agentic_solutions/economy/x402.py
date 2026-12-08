"""x402 v2 wire adapter: parse a 402 quote, pick a payable requirement, encode/decode headers.

Pure protocol handling, no network and no keys. Payload signing lives with the wallet.
"""

from __future__ import annotations

import base64
import binascii
import json
from dataclasses import dataclass

BASE_SEPOLIA = "eip155:84532"
USDC_BASE_SEPOLIA = "0x036CbD53842c5426634e7929541eC2318f3dCF7e"
USDC_DECIMALS = 6


class X402Error(Exception):
    """A malformed or unusable x402 message."""


@dataclass(frozen=True)
class Requirement:
    scheme: str
    network: str
    asset: str
    amount: int
    pay_to: str
    max_timeout_s: int
    extra: dict
    raw: dict

    @property
    def amount_usd(self) -> float:
        return self.amount / 10**USDC_DECIMALS


@dataclass(frozen=True)
class Quote:
    x402_version: int
    resource: str
    requirements: tuple[Requirement, ...]
    raw: dict


@dataclass(frozen=True)
class Settlement:
    success: bool
    tx: str | None
    network: str | None
    payer: str | None
    raw: dict


def _decode_json_object(header: str, what: str) -> dict:
    try:
        data = json.loads(base64.b64decode(header.strip(), validate=True))
    except (binascii.Error, ValueError) as exc:
        raise X402Error(f"{what} is not base64 JSON") from exc
    if not isinstance(data, dict):
        raise X402Error(f"{what} must be a JSON object")
    return data


def _to_int(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise X402Error(f"{name} must be an integer")
    try:
        return int(value)
    except ValueError as exc:
        raise X402Error(f"{name} must be an integer") from exc


def _requirement(entry: dict) -> Requirement | None:
    # Entries priced in decimals (e.g. XRPL issued currency) are not base-unit
    # integers; they are never payable here, so they are left out.
    amount = entry.get("amount")
    if isinstance(amount, int) and not isinstance(amount, bool):
        amount = str(amount)
    if not isinstance(amount, str) or not (amount.isascii() and amount.isdigit()):
        return None
    timeout = _to_int(entry.get("maxTimeoutSeconds", 0), "maxTimeoutSeconds")
    return Requirement(
        scheme=str(entry.get("scheme", "")),
        network=str(entry.get("network", "")),
        asset=str(entry.get("asset", "")),
        amount=int(amount),
        pay_to=str(entry.get("payTo", "")),
        max_timeout_s=timeout,
        extra=dict(entry.get("extra") or {}),
        raw=entry,
    )


def parse_payment_required(header: str) -> Quote:
    data = _decode_json_object(header, "PAYMENT-REQUIRED header")
    accepts = data.get("accepts")
    if not isinstance(accepts, list):
        raise X402Error("PAYMENT-REQUIRED has no 'accepts' list")
    reqs = tuple(r for e in accepts if isinstance(e, dict) and (r := _requirement(e)))
    if not reqs:
        raise X402Error("PAYMENT-REQUIRED has no usable requirements")
    resource = data.get("resource")
    url = resource.get("url", "") if isinstance(resource, dict) else str(resource or "")
    return Quote(_to_int(data.get("x402Version", 2), "x402Version"), url, reqs, data)


def select_requirement(quote: Quote) -> Requirement | None:
    for r in quote.requirements:
        if (
            r.scheme == "exact"
            and r.network == BASE_SEPOLIA
            and r.asset.lower() == USDC_BASE_SEPOLIA.lower()
        ):
            return r
    return None


def encode_payment_signature(payload: dict) -> str:
    """Value for the PAYMENT-SIGNATURE request header."""
    return base64.b64encode(json.dumps(payload).encode()).decode()


def decode_payment_response(header: str) -> Settlement:
    """Parse the PAYMENT-RESPONSE header into a Settlement."""
    data = _decode_json_object(header, "PAYMENT-RESPONSE header")
    return Settlement(
        success=bool(data.get("success")),
        tx=data.get("transaction"),
        network=data.get("network"),
        payer=data.get("payer"),
        raw=data,
    )

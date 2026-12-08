"""The wallet: enforces spending policy before it signs, keeps a ledger, reads the balance.

The agent decides what is worth buying; the wallet decides what may be paid.
`check` never touches the key, so a refusal signs nothing. The key is never
shown in `repr`, payloads, errors or logs.
"""

from __future__ import annotations

import math
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import httpx
from eth_account import Account
from x402.mechanisms.evm.exact import ExactEvmScheme
from x402.schemas import PaymentPayload, PaymentRequirements

from .x402 import (
    BASE_SEPOLIA,
    USDC_BASE_SEPOLIA,
    USDC_DECIMALS,
    Quote,
    Requirement,
    select_requirement,
)

_UNIT = 10**USDC_DECIMALS
_BALANCE_OF = "0x70a08231"


def _units(usd: float) -> int:
    if not math.isfinite(usd) or usd < 0:
        usd = 0.0
    return round(usd * _UNIT)


def _usd(x: float) -> str:
    return f"${x:.3f}"


@dataclass(frozen=True)
class Policy:
    per_call_usd: float = 0.01
    per_chat_usd: float = 0.05
    per_day_usd: float = 1.00


class Ledger:
    """Payments the wallet made, in SQLite. Simulated and live spends are kept apart."""

    def __init__(self, path: str):
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS payments ("
                "ts REAL, day TEXT, thread_id TEXT, ticker TEXT, amount INTEGER, "
                "tx TEXT, network TEXT, simulated INTEGER)"
            )

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path)

    def record(
        self, thread_id: str, ticker: str, amount: int, tx: str | None, network: str, simulated: bool
    ) -> None:
        now = time.time()
        day = datetime.fromtimestamp(now, timezone.utc).date().isoformat()
        with self._connect() as db:
            db.execute(
                "INSERT INTO payments VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (now, day, thread_id, ticker, amount, tx, network, int(simulated)),
            )

    def spent_today_usd(self, simulated: bool) -> float:
        day = datetime.now(timezone.utc).date().isoformat()
        with self._connect() as db:
            (total,) = db.execute(
                "SELECT COALESCE(SUM(amount), 0) FROM payments WHERE day = ? AND simulated = ?",
                (day, int(simulated)),
            ).fetchone()
        return total / _UNIT


class ChainBalance:
    """USDC balance of an address on Base Sepolia, by JSON-RPC eth_call."""

    def __init__(self, rpc_url: str, address: str, transport: httpx.AsyncBaseTransport | None = None):
        self.rpc_url = rpc_url
        self.address = address
        self._transport = transport

    async def read(self) -> float:
        data = _BALANCE_OF + self.address.removeprefix("0x").lower().rjust(64, "0")
        body = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "eth_call",
            "params": [{"to": USDC_BASE_SEPOLIA, "data": data}, "latest"],
        }
        async with httpx.AsyncClient(transport=self._transport, timeout=10) as client:
            resp = await client.post(self.rpc_url, json=body)
        if resp.status_code >= 400:  # never raise_for_status: its message carries the RPC URL
            raise RuntimeError(f"The balance service answered {resp.status_code}.")
        try:
            result = resp.json()["result"]
        except (ValueError, KeyError, TypeError):
            raise RuntimeError("The balance service sent no balance.") from None
        return int(result, 16) / _UNIT


class SimulatedBalance:
    def __init__(self, start: float = 20.0):
        self._balance = start

    async def read(self) -> float:
        return self._balance

    def spend(self, amount_usd: float) -> None:
        self._balance -= amount_usd


class Wallet:
    def __init__(
        self,
        key: str | None,
        address: str,
        policy: Policy,
        ledger: Ledger,
        balance: ChainBalance | SimulatedBalance,
        simulated: bool,
    ):
        self._key = key
        self.address = address
        self.policy = policy
        self.ledger = ledger
        self.balance = balance
        self.simulated = simulated

    @classmethod
    def from_key(
        cls,
        key: str | None,
        *,
        policy: Policy,
        ledger: Ledger,
        balance: ChainBalance | SimulatedBalance,
        simulated: bool,
    ) -> Wallet:
        account = Account.from_key(key) if key else Account.create()
        return cls(account.key.hex(), account.address, policy, ledger, balance, simulated)

    def __repr__(self) -> str:
        return f"Wallet(address={self.address!r}, simulated={self.simulated})"

    def check(
        self, quote: Quote, max_price_usd: float, spent_chat_usd: float
    ) -> tuple[Requirement | None, str | None]:
        """The requirement to pay, or the refusal copy. Never touches the key."""
        req = select_requirement(quote)
        if req is None:
            networks = ", ".join(dict.fromkeys(r.network for r in quote.requirements))
            return None, (
                "Refused: the wallet pays only in test USDC on Base Sepolia, "
                f"and this service asked for {networks}."
            )
        price = req.amount
        if price > _units(max_price_usd):
            return None, (
                f"Refused: the price {_usd(req.amount_usd)} is above your limit of {_usd(max_price_usd)}."
            )
        if price > _units(self.policy.per_call_usd):
            return None, (
                f"Refused: {_usd(req.amount_usd)} is above the wallet's limit of "
                f"{_usd(self.policy.per_call_usd)} per call."
            )
        if _units(spent_chat_usd) + price > _units(self.policy.per_chat_usd):
            return None, (
                f"Refused: this chat has spent {_usd(spent_chat_usd)} of its "
                f"{_usd(self.policy.per_chat_usd)} limit."
            )
        spent_today = self.ledger.spent_today_usd(self.simulated)
        if _units(spent_today) + price > _units(self.policy.per_day_usd):
            return None, (
                f"Refused: the wallet has spent {_usd(spent_today)} of its "
                f"{_usd(self.policy.per_day_usd)} limit today."
            )
        return req, None

    def sign(self, quote: Quote, req: Requirement) -> dict:
        """The x402 payment payload (wire form) for a requirement on Base Sepolia."""
        if req.network != BASE_SEPOLIA or req.asset.lower() != USDC_BASE_SEPOLIA.lower():
            raise ValueError("the wallet signs only for test USDC on Base Sepolia")
        if self._key is None:
            raise ValueError("no wallet key")
        requirements = PaymentRequirements.model_validate(req.raw)
        inner = ExactEvmScheme(Account.from_key(self._key)).create_payment_payload(requirements)
        inner.pop("__extensions", None)
        payload = PaymentPayload(
            x402_version=2, payload=inner, accepted=requirements, resource=quote.raw.get("resource")
        )
        return payload.model_dump(by_alias=True, exclude_none=True, mode="json")

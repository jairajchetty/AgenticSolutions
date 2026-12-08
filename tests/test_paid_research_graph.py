"""The Paid research agent: price, buy, record, with a stand-in Buyer and a fake model."""
import json
from pathlib import Path

import httpx
import pytest
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from agentic_solutions.agents.paid_research_agent.graph import (
    LIFELINES, MAX_TOOL_ROUNDS, NO_TOOLS, build_graph)
from agentic_solutions.agents.paid_research_agent.prompts import NO_WALLET
from agentic_solutions.economy.buyer import Buyer
from agentic_solutions.economy.standin import build_standin
from agentic_solutions.economy.wallet import Ledger, Policy, SimulatedBalance, Wallet

pytestmark = pytest.mark.anyio

PAY_TO = "0x3177FA489523ddF60f293898f7Ee5912576f3d9b"
FACTS = json.loads((Path(__file__).parent.parent / "src/agentic_solutions/economy/sample_facts.json").read_text())


class RecordingModel:
    def __init__(self, replies):
        self.replies = list(replies)
        self.choices = []
        self._choice = None

    def bind_tools(self, tools, tool_choice=None, **_):
        bound = RecordingModel.__new__(RecordingModel)
        bound.__dict__ = self.__dict__.copy()
        bound._parent = self
        bound._choice = tool_choice
        return bound

    async def ainvoke(self, messages, config=None):
        parent = getattr(self, "_parent", self)
        parent.choices.append(self._choice)
        return parent.replies.pop(0)


def call(name, args, id_):
    return AIMessage("", tool_calls=[{"name": name, "args": args, "id": id_}])


def make_buyer(tmp_path, per_chat=0.05):
    balance = SimulatedBalance(20.0)
    wallet = Wallet.from_key(None, policy=Policy(per_chat_usd=per_chat),
                             ledger=Ledger(str(tmp_path / "x402.sqlite")), balance=balance, simulated=True)
    http = httpx.AsyncClient(transport=httpx.ASGITransport(build_standin(FACTS, PAY_TO, balance)),
                             base_url="http://standin")
    return Buyer("http://standin/v1/sec/company-facts", http, wallet, True)


async def start(model, buyer):
    g = build_graph(buyer=buyer, checkpointer=InMemorySaver(), llm_factory=lambda: model)
    cfg = {"configurable": {"thread_id": "t"}}
    await g.ainvoke({"messages": []}, cfg)
    return g, cfg


async def test_price_then_buy_records_payment_and_sequence(tmp_path):
    model = RecordingModel([call("get_price", {"ticker": "MSFT"}, "c1"),
                            call("buy_company_facts", {"ticker": "MSFT", "max_price_usd": 0.01}, "c2"),
                            AIMessage("Done.")])
    g, cfg = await start(model, make_buyer(tmp_path))
    await g.ainvoke(Command(resume="Microsoft revenue?"), cfg)
    values = (await g.aget_state(cfg)).values
    assert len(values["payments"]) == 1
    p = values["payments"][0]
    assert p["ticker"] == "MSFT" and p["simulated"] is True and p["turn"] == 1 and p["tx"].startswith("0x")
    rows = {(e["from"], e["to"], e["kind"]) for e in values["sequence"]}
    assert ("agent", "tools", "call") in rows
    assert ("wallet", "wallet", "note") in rows
    assert any(e["from"] == "tools" and e["to"] == "wallet" and e["label"] == "record spend"
               for e in values["sequence"])
    assert all(e["type"] == "seq" and e["turn"] == 1 for e in values["sequence"])
    ids = {i for i, _ in LIFELINES}
    assert all(e["from"] in ids and e["to"] in ids for e in values["sequence"])
    assert values["sequence"][-1]["label"] == "answers"


async def test_second_purchase_over_chat_limit_is_refused(tmp_path):
    buy = {"max_price_usd": 0.01}
    model = RecordingModel([call("buy_company_facts", {"ticker": "AAPL", **buy}, "c1"),
                            call("buy_company_facts", {"ticker": "NVDA", **buy}, "c2"), AIMessage("Done.")])
    g, cfg = await start(model, make_buyer(tmp_path, per_chat=0.005))
    await g.ainvoke(Command(resume="Compare"), cfg)
    values = (await g.aget_state(cfg)).values
    tools = [m for m in values["messages"] if m.type == "tool"]
    assert tools[1].content == "Refused: this chat has spent $0.003 of its $0.005 limit."
    assert len(values["payments"]) == 1


async def test_no_buyer_says_wallet_not_set_up():
    model = RecordingModel([call("get_price", {"ticker": "MSFT"}, "c1"), AIMessage("Sorry.")])
    g, cfg = await start(model, None)
    await g.ainvoke(Command(resume="Microsoft?"), cfg)
    values = (await g.aget_state(cfg)).values
    assert [m.content for m in values["messages"] if m.type == "tool"] == [NO_WALLET]
    assert values["payments"] == [] if "payments" in values else True


async def test_tool_round_cap(tmp_path):
    replies = [call("get_price", {"ticker": "MSFT"}, f"c{i}") for i in range(MAX_TOOL_ROUNDS)]
    model = RecordingModel(replies + [AIMessage("Done.")])
    g, cfg = await start(model, make_buyer(tmp_path))
    await g.ainvoke(Command(resume="Everything?"), cfg)
    assert model.choices[-1] == NO_TOOLS and len(model.choices) == MAX_TOOL_ROUNDS + 1


async def test_tool_results_never_carry_key_or_signature(tmp_path):
    buyer = make_buyer(tmp_path)
    model = RecordingModel([call("buy_company_facts", {"ticker": "MSFT", "max_price_usd": 0.01}, "c1"),
                            AIMessage("Done.")])
    g, cfg = await start(model, buyer)
    await g.ainvoke(Command(resume="Microsoft?"), cfg)
    text = json.dumps((await g.aget_state(cfg)).values, default=str)
    assert buyer.wallet._key not in text and buyer.wallet._key.removeprefix("0x") not in text
    import re
    assert not re.search(r"0x[0-9a-fA-F]{130}", text)  # no raw 65-byte signature anywhere


@pytest.mark.parametrize("cap", ["NaN", "inf", "-1"])
async def test_non_finite_or_negative_cap_is_a_refusal_not_a_crash(tmp_path, cap):
    model = RecordingModel([call("buy_company_facts", {"ticker": "MSFT", "max_price_usd": cap}, "c1"),
                            AIMessage("Done.")])
    g, cfg = await start(model, make_buyer(tmp_path))
    await g.ainvoke(Command(resume="Microsoft?"), cfg)
    values = (await g.aget_state(cfg)).values
    tools = [m for m in values["messages"] if m.type == "tool"]
    assert tools[0].content.startswith("Refused") and not values.get("payments")

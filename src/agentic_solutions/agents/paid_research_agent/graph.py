"""Paid research: a ReAct agent that buys SEC company facts per call, paying in test USDC over x402.

    START -> ask --(question)--> agent --(price / buy)--> tools -> agent
              ^  --(stop)--> END   \\--(answer)--> ask
              +--(empty)--+

The agent decides what is worth buying; the wallet (inside the Buyer) decides what may be paid.
Each step is also emitted as a `seq` event for the sequence diagram, streamed as it happens
and kept in `sequence`. The key and the raw signature never reach an event or a tool result.
"""
from __future__ import annotations

import math
import operator
from typing import TYPE_CHECKING, Annotated, Literal, TypedDict
from uuid import uuid4

from langchain_core.messages import AIMessage, SystemMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import StructuredTool
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.types import Command
from pydantic import BaseModel, Field

from agentic_solutions.agents.chat_agent.graph import STOP_WORD
from agentic_solutions.agents.interrupt_chat_agent.graph import ask as ask_for_text
from agentic_solutions.common.llm import LLMFactory, declined_or, get_llm

from .prompts import NO_WALLET, SYSTEM_PROMPT

if TYPE_CHECKING:  # the economy extra may be missing: never import it at module load
    from agentic_solutions.economy.buyer import Buyer

MAX_TOOL_ROUNDS = 6
NO_TOOLS = {"type": "none"}
STEP_LIMIT = "I've reached the step limit for this question. Here is what I found."

LIFELINES = (("agent", "Agent"), ("tools", "Tools"), ("wallet", "Wallet"),
             ("seller", "SEC service"), ("facilitator", "Facilitator"), ("chain", "Base Sepolia"))

EDGE_LABELS = {
    ("ask", "__end__"): ("stop", 'You typed "stop": the conversation ends.'),
    ("ask", "ask"): ("empty", "Empty message: wait for the next one."),
    ("ask", "agent"): ("question", "Any other message goes to the agent."),
    ("agent", "tools"): ("price / buy",
                         f"The model asked for a price or a purchase ({MAX_TOOL_ROUNDS} rounds per question "
                         "at most). The wallet's policy runs before anything is signed."),
    ("agent", "ask"): ("answer", "The model answered from the facts it bought."),
}

LAYOUT = {
    "positions": {
        "__start__": (300, 0), "ask": (300, 110), "__end__": (560, 110),
        "agent": (300, 300), "tools": (600, 300),
    },
    "bends": {
        ("ask", "agent"): 70, ("agent", "ask"): 70,
        ("agent", "tools"): 34, ("tools", "agent"): 34,
    },
}


class State(TypedDict):
    messages: Annotated[list, add_messages]
    tool_rounds: int
    turn: int
    payments: Annotated[list[dict], operator.add]
    sequence: Annotated[list[dict], operator.add]


class PriceArgs(BaseModel):
    ticker: str = Field(description="The stock ticker, for example MSFT.")


class BuyArgs(BaseModel):
    ticker: str = Field(description="The stock ticker, for example MSFT.")
    max_price_usd: float = Field(description="The most you will pay for this call, in USD. Not above the quoted price.")


def _noop(**_):  # the tools node runs the calls itself; these only describe them to the model
    return ""


TOOLS = [
    StructuredTool.from_function(
        _noop, name="get_price", args_schema=PriceArgs,
        description="Ask the SEC data service for its price for a company's facts. Pays nothing."),
    StructuredTool.from_function(
        _noop, name="buy_company_facts", args_schema=BuyArgs,
        description="Pay the service (up to max_price_usd) and get a company's latest SEC facts. "
                    "The wallet may refuse; the result says why."),
]


def short_tx(tx: str) -> str:
    return f"{tx[:6]}…{tx[-2:]}"


def _money(v) -> str:
    if not isinstance(v, (int, float)):
        return "n/a"
    a = abs(v)
    for size, suffix in ((1e12, "T"), (1e9, "B"), (1e6, "M")):
        if a >= size:
            return f"${v / size:.2f}{suffix}"
    return f"${v:,.0f}"


def _metric(row: dict | None, key: str, eps: bool = False) -> str | None:
    m = (row or {}).get(key)
    if not isinstance(m, dict) or "value" not in m:
        return None
    return f"{key.replace('_', ' ')} " + (f"${m['value']:.2f}" if eps else _money(m["value"]))


def facts_text(ticker: str, facts: dict | None) -> str:
    if not facts:
        return f"{ticker}: the service sent no usable data."
    lines = [f"{ticker} ({facts.get('name', 'unknown company')})"]
    for label, key in (("Latest annual", "latest_annual"), ("Latest quarter", "latest_quarter")):
        row = facts.get(key) or {}
        rev = row.get("revenue") or {}
        when = f" (to {rev['end']}, {rev.get('form', '')})" if rev.get("end") else ""
        parts = [p for p in (_metric(row, "revenue"), _metric(row, "net_income"),
                             _metric(row, "operating_income"), _metric(row, "eps_diluted", eps=True),
                             _metric(row, "operating_cash_flow")) if p]
        if parts:
            lines.append(f"{label}{when}: " + ", ".join(parts))
    bal = facts.get("latest_balance") or {}
    parts = [p for p in (_metric(bal, "cash"), _metric(bal, "assets"), _metric(bal, "liabilities"),
                         _metric(bal, "stockholders_equity")) if p]
    if parts:
        end = (bal.get("cash") or {}).get("end")
        lines.append("Balance sheet" + (f" (at {end})" if end else "") + ": " + ", ".join(parts))
    return "\n".join(lines)


def _price_text(r: dict) -> str:
    if "error" in r:
        return f"Error: {r['error']} Nothing was paid."
    network = "Base Sepolia" if r["network"] == "eip155:84532" else r["network"]
    return (f"{r['ticker']} company facts cost ${r['price_usd']:.3f} in USDC on {network}, "
            f"payable to {r['pay_to']}. Nothing has been paid.")


def _buy_text(ticker: str, r: dict) -> str:
    if r["status"] != "bought":
        return f"{r['message']}" if r["status"] == "refused" else f"Error: {r['message']}"
    p = r["payment"]
    tag = " (simulated)" if p["simulated"] else ""
    return (f"{facts_text(ticker, r['facts'])}\n{r['message']}\n"
            f"Receipt: - {ticker} ${p['amount_usd']:.3f} tx {short_tx(p['tx'])}{tag}")


def _short_result(text: str) -> str:
    first = text.splitlines()[0] if text else ""
    return first if len(first) <= 90 else first[:89] + "…"


def _question(state: State) -> str:
    for m in reversed(state["messages"]):
        if m.type == "human":
            return m.content if isinstance(m.content, str) else str(m.content)
    return ""


def build_graph(*, buyer: Buyer | None, checkpointer=None, llm_factory: LLMFactory | None = None,
                unavailable: str = NO_WALLET):
    """Wire the agent. With `buyer=None` (live without a key, or no economy extra) both tools say why."""

    def ask(state: State) -> Command[Literal["agent", "ask", "__end__"]]:
        update = ask_for_text(state)
        text = str(update["messages"][0][1]).strip()
        if not text:
            return Command(goto="ask")
        if text.lower() == STOP_WORD:
            return Command(goto=END, update={**update, "tool_rounds": 0})
        return Command(goto="agent", update={**update, "tool_rounds": 0, "turn": state.get("turn", 0) + 1})

    async def agent(state: State, config: RunnableConfig) -> Command[Literal["tools", "ask"]]:
        rounds = state.get("tool_rounds", 0)
        llm = (llm_factory or get_llm)()
        if rounds >= MAX_TOOL_ROUNDS:
            llm = llm.bind_tools(TOOLS, tool_choice=NO_TOOLS)
        else:
            llm = llm.bind_tools(TOOLS)
        reply = declined_or(await llm.ainvoke([SystemMessage(SYSTEM_PROMPT), *state["messages"]], config))
        calls = reply.tool_calls
        if rounds >= MAX_TOOL_ROUNDS and calls:
            reply = AIMessage(reply.text.strip() or STEP_LIMIT)
            calls = []
        if calls:
            return Command(goto="tools", update={"messages": [reply], "tool_rounds": rounds + 1})
        event = {"type": "seq", "from": "agent", "to": "agent", "label": "answers", "kind": "note",
                 "detail": None, "turn": state.get("turn", 0)}
        get_stream_writer()(event)
        return Command(goto="ask", update={"messages": [reply], "sequence": [event]})

    async def tools(state: State, config: RunnableConfig) -> dict:
        write = get_stream_writer()
        turn = state.get("turn", 0)
        thread_id = str(config.get("configurable", {}).get("thread_id", ""))
        rows: list[dict] = []
        bought: list[dict] = []
        spent = sum(p["amount_usd"] for p in state.get("payments", []))

        def emit(event: dict) -> None:
            event = {**event, "turn": turn}
            write(event)
            if event["type"] == "seq":
                rows.append(event)

        messages = []
        for call in state["messages"][-1].tool_calls:
            name, args = call["name"], call["args"]
            shown = ", ".join(f"{k}={v}" for k, v in args.items())
            emit({"type": "seq", "from": "agent", "to": "tools", "label": f"{name}({shown})",
                  "kind": "call", "detail": None})
            ticker = str(args.get("ticker", "")).strip().upper()
            if buyer is None:
                text = unavailable
            elif name == "get_price":
                text = _price_text(await buyer.get_price(ticker, emit))
            elif name == "buy_company_facts":
                try:
                    cap = float(args.get("max_price_usd", 0))
                except (TypeError, ValueError):
                    cap = 0.0
                if not math.isfinite(cap) or cap < 0:
                    cap = 0.0
                r = await buyer.buy(ticker, cap, spent, thread_id, emit)
                text = _buy_text(ticker, r)
                if r["status"] == "bought":
                    p = r["payment"]
                    spent += p["amount_usd"]
                    bought.append({"ticker": ticker, "amount_usd": p["amount_usd"], "tx": p["tx"],
                                   "network": p["network"], "simulated": p["simulated"], "turn": turn})
            else:
                text = f"Error: unknown tool {name}."
            emit({"type": "seq", "from": "tools", "to": "agent", "label": _short_result(text),
                  "kind": "return", "detail": None})
            messages.append(ToolMessage(text, name=name, tool_call_id=call["id"] or uuid4().hex))
        return {"messages": messages, "payments": bought, "sequence": rows}

    builder = StateGraph(State)
    builder.add_node("ask", ask)
    builder.add_node("agent", agent)
    builder.add_node("tools", tools)
    builder.add_edge(START, "ask")
    builder.add_edge("tools", "agent")
    return builder.compile(checkpointer=checkpointer)

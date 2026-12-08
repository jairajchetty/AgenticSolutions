"""The Paid research demo on the offline script and the in-process stand-in seller."""
import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from agentic_solutions.agents.paid_research_agent.graph import LIFELINES
from agentic_solutions.web.app import _open_economy
from agentic_solutions.web.config import Settings
from agentic_solutions.web.registry import PATTERNS, BuildContext, offline_factory
from fakes import make_guard
from contextlib import AsyncExitStack

pytestmark = pytest.mark.anyio
SAMPLES = PATTERNS["paid_research"].samples
EXPECTED = {SAMPLES[0]: ["MSFT"], SAMPLES[1]: ["AAPL", "NVDA"], SAMPLES[2]: ["TSLA"]}


@pytest.fixture
async def run(tmp_path):
    settings = Settings(x402_ledger_db=str(tmp_path / "x402.sqlite"))  # explicit: no key, whatever the env holds
    async with AsyncExitStack() as stack:
        economy = await _open_economy(settings, stack, None)
        spec = PATTERNS["paid_research"]
        graph = spec.build(BuildContext(offline_factory("paid_research", 0), InMemorySaver(), make_guard(),
                                        economy=economy))

        async def ask(question):
            cfg = {"configurable": {"thread_id": question[:40]}}
            await graph.ainvoke(spec.start_input(), cfg)
            await graph.ainvoke(Command(resume=question), cfg)
            return graph, cfg

        yield ask


@pytest.mark.parametrize("sample", SAMPLES)
async def test_sample_pays_and_answers(run, sample):
    graph, cfg = await run(sample)
    state = await graph.aget_state(cfg)
    assert state.next == ("ask",)
    answer = state.values["messages"][-1].content
    paid = answer.split("Paid:")[1]
    for ticker in EXPECTED[sample]:
        assert f"- {ticker} $0.003 tx 0x" in paid and "(simulated)" in paid
    assert [p["ticker"] for p in state.values["payments"]] == EXPECTED[sample]
    ids = {i for i, _ in LIFELINES}
    assert all(e["from"] in ids and e["to"] in ids for e in state.values["sequence"])


async def test_free_text_falls_back_to_one_msft_purchase(run):
    graph, cfg = await run("Tell me something")
    assert [p["ticker"] for p in (await graph.aget_state(cfg)).values["payments"]] == ["MSFT"]

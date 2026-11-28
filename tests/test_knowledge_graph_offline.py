"""The Knowledge Graph demo on the offline (scripted) model, against the shipped ontology.

Every fact in an answer's "Facts:" list must name entities that a tool returned in that run.
"""
import re
from pathlib import Path

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from agentic_solutions.common.mcp_client import InProcessMcpClient
from agentic_solutions.mcp_servers.ontology.graph import OntologyStore
from agentic_solutions.mcp_servers.ontology.server import build_server
from agentic_solutions.web.registry import PATTERNS, BuildContext, offline_factory
from fakes import make_guard

pytestmark = pytest.mark.anyio
ENTERPRISE = Path("src/agentic_solutions/mcp_servers/ontology/ontologies/enterprise.ttl")
SAMPLES = PATTERNS["knowledge_graph"].samples
FACT = re.compile(r"^- (\S+) (\S+) (\S+)( \(inferred\))?$", re.M)


@pytest.fixture
async def run():
    store = OntologyStore(ENTERPRISE)
    store.refresh()
    async with InProcessMcpClient(build_server(store), unavailable="Error: unavailable") as client:
        spec = PATTERNS["knowledge_graph"]
        graph = spec.build(BuildContext(offline_factory("knowledge_graph", 0), InMemorySaver(), make_guard(),
                                        ontology=client))

        async def ask(question):
            cfg = {"configurable": {"thread_id": question[:40]}}
            await graph.ainvoke(spec.start_input(), cfg)
            await graph.ainvoke(Command(resume=question), cfg)
            return (await graph.aget_state(cfg)).values["messages"]

        yield ask


def tools_called(messages):
    return [c["name"] for m in messages if m.type == "ai" for c in m.tool_calls]


def tool_text(messages):
    return " ".join(m.content for m in messages if m.type == "tool")


async def test_impact_sample(run):
    messages = await run(SAMPLES[0])
    assert tools_called(messages) == ["describe_schema", "find_entities", "query", "explain"]
    answer = messages[-1].content
    assert "Finance" in answer
    assert "- ex:DBServer01 ex:impactsBusinessUnit ex:FinanceBU (inferred)" in answer


async def test_dependents_sample(run):
    messages = await run(SAMPLES[1])
    facts = {(s, o) for s, _p, o, _i in FACT.findall(messages[-1].content)}
    assert {("ex:AP_INVOICES", "ex:FIN_DB"), ("ex:OracleERP", "ex:FIN_DB")} <= facts


async def test_not_modelled_sample(run):
    messages = await run(SAMPLES[2])
    answer = messages[-1].content
    assert tools_called(messages)[0] == "describe_schema"
    assert "doesn't model business processes" in answer and "Facts:" not in answer


async def test_every_fact_comes_from_a_tool_result(run):
    for sample in SAMPLES:
        messages = await run(sample)
        seen = tool_text(messages)
        for s, p, o, _inferred in FACT.findall(messages[-1].content):
            assert s in seen and o in seen, (sample, s, p, o)


HR_UNIT = """
ex:HRBU a ex:BusinessUnit ; rdfs:label "Human Resources"@en .
ex:PayrollApp a ex:EnterpriseApplication ; rdfs:label "Payroll"@en ; ex:ownedByBusinessUnit ex:HRBU .
ex:FIN_DB ex:supportsApplication ex:PayrollApp .
"""


async def test_impact_answer_follows_the_data(tmp_path):
    path = tmp_path / "enterprise.ttl"
    path.write_text(ENTERPRISE.read_text() + HR_UNIT)
    store = OntologyStore(path)
    store.refresh()
    async with InProcessMcpClient(build_server(store), unavailable="Error: unavailable") as client:
        spec = PATTERNS["knowledge_graph"]
        graph = spec.build(BuildContext(offline_factory("knowledge_graph", 0), InMemorySaver(), make_guard(),
                                        ontology=client))
        cfg = {"configurable": {"thread_id": "hr"}}
        await graph.ainvoke(spec.start_input(), cfg)
        await graph.ainvoke(Command(resume=SAMPLES[0]), cfg)
        answer = (await graph.aget_state(cfg)).values["messages"][-1].content
    body = answer.split("Facts:")[0]
    assert "2 business units" in body and "ex:HRBU" in body and "ex:FinanceBU" in body
    assert "the Finance business unit (" not in body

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


def inferred_objects(answer, subject, prop):
    return [o for s_, p_, o, inferred in FACT.findall(answer) if s_ == subject and p_ == prop and inferred]


async def test_table_change_sample(run):  # Review Focus 3
    answer = (await run(SAMPLES[0]))[-1].content
    processes = inferred_objects(answer, "ex:CustomerMaster", "ex:impactsProcess")
    assert len(processes) >= 3 and len(processes) == len(set(processes))
    assert "Order to Cash" in answer or "ex:OrderToCash" in answer


async def test_server_alias_sample(run):
    messages = await run(SAMPLES[1])
    lookups = [c["args"] for m in messages if m.type == "ai" for c in m.tool_calls
               if c["name"] in ("find_entities", "describe_entity")]
    assert any("dbsrv01" in str(a).lower() for a in lookups)
    assert len(inferred_objects(messages[-1].content, "ex:DBServer01", "ex:impactsBusinessUnit")) >= 4


async def test_single_server_sample(run):
    answer = (await run(SAMPLES[2]))[-1].content
    hosted = {(s_, o) for s_, p_, o, _i in FACT.findall(answer) if p_ == "ex:hostedOn"}
    apps = {a for a, _ in hosted}
    assert len(apps) >= 2 and len(hosted) == len(apps)  # one server each
    assert ("ex:GeneralLedger", "ex:erpapp01") in hosted


async def test_samples_use_what_their_lookups_found(run):  # review minor 6/7, raised
    table = await run(SAMPLES[0])
    queries = [c["args"]["sparql"] for m in table if m.type == "ai" for c in m.tool_calls if c["name"] == "query"]
    found = [m for m in table if m.type == "tool" and m.name == "find_entities"]
    assert found and "ex:CustomerMaster" in found[0].content and "ex:CustomerMaster" in queries[0]
    server = await run(SAMPLES[1])
    lookups = [c for m in server if m.type == "ai" for c in m.tool_calls]
    assert any(c["name"] == "describe_entity" and c["args"].get("entity") == "dbsrv01" for c in lookups)


async def test_cost_not_modelled_sample(run):
    messages = await run(SAMPLES[3])
    answer = messages[-1].content
    assert tools_called(messages)[0] == "describe_schema"
    assert "doesn't model costs" in answer and "Facts:" not in answer


async def test_every_fact_comes_from_a_tool_result(run):
    for sample in SAMPLES:
        messages = await run(sample)
        seen = tool_text(messages)
        for s, p, o, _inferred in FACT.findall(messages[-1].content):
            assert s in seen and o in seen, (sample, s, p, o)


EXTRA_UNIT = """
ex:LogisticsBU a ex:BusinessUnit ; rdfs:label "Logistics"@en .
ex:FleetApp a ex:EnterpriseApplication ; rdfs:label "Fleet"@en ; ex:ownedByBusinessUnit ex:LogisticsBU ;
    ex:criticality "low" ; ex:hostedOn ex:opsapp01 .
ex:LEDGER_DB ex:supportsApplication ex:FleetApp .
"""


async def test_server_answer_follows_the_data(tmp_path):
    path = tmp_path / "enterprise.ttl"
    path.write_text(ENTERPRISE.read_text() + EXTRA_UNIT)
    store = OntologyStore(path)
    store.refresh()
    async with InProcessMcpClient(build_server(store), unavailable="Error: unavailable") as client:
        spec = PATTERNS["knowledge_graph"]
        graph = spec.build(BuildContext(offline_factory("knowledge_graph", 0), InMemorySaver(), make_guard(),
                                        ontology=client))
        cfg = {"configurable": {"thread_id": "extra"}}
        await graph.ainvoke(spec.start_input(), cfg)
        await graph.ainvoke(Command(resume=SAMPLES[1]), cfg)
        answer = (await graph.aget_state(cfg)).values["messages"][-1].content
    body = answer.split("Facts:")[0]
    assert "6 business units" in body and "ex:LogisticsBU" in body

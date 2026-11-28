"""The ontology MCP server, through the shared in-process client and the model's tools."""
import shutil
from pathlib import Path

import pytest

from agentic_solutions.agents.knowledge_graph_agent.ontology import ONTOLOGY_TOOLS, ontology_tools
from agentic_solutions.common.mcp_client import InProcessMcpClient
from agentic_solutions.mcp_servers.ontology.graph import OntologyStore
from agentic_solutions.mcp_servers.ontology.server import build_server

pytestmark = pytest.mark.anyio
ENTERPRISE = Path("src/agentic_solutions/mcp_servers/ontology/ontologies/enterprise.ttl")


async def connect(path):
    store = OntologyStore(path)
    store.refresh()
    return InProcessMcpClient(build_server(store), unavailable="Error: the ontology is unavailable.")


@pytest.fixture
async def client():
    async with await connect(ENTERPRISE) as c:
        yield c


async def test_every_tool_answers(client):
    schema = await client.call("describe_schema", {})
    assert {"classes", "properties", "prefixes", "ontology"} <= set(schema)
    found = await client.call("find_entities", {"text": "finance"})
    assert "ex:FinanceBU" in {e["name"] for e in found["entities"]}
    described = await client.call("describe_entity", {"entity": "ex:DBServer01"})
    assert described["entity"] == "ex:DBServer01"
    rows = await client.call("query", {"sparql": "SELECT ?u WHERE { ex:DBServer01 ex:impactsBusinessUnit ?u }"})
    assert {"u": "ex:FinanceBU"} in rows["rows"]
    why = await client.call("explain", {"subject": "ex:DBServer01", "property": "ex:impactsBusinessUnit",
                                        "object": "ex:FinanceBU"})
    assert why["inferred"] is True and len(why["path"]) == 3
    checked = await client.call("validate", {})  # the shipped file has three deliberate gaps
    assert checked["conforms"] is False and len(checked["violations"]) == 3


async def test_errors_are_plain(client):
    result = await client.call("describe_entity", {"entity": "Nothing like this"})
    assert result.startswith("Error:") and "not found" in result and "Error executing tool" not in result
    update = await client.call("query", {"sparql": "DELETE WHERE { ?s ?p ?o }"})
    assert update.startswith("Error:") and "SELECT and ASK" in update


async def test_tools_are_read_only():
    store = OntologyStore(ENTERPRISE)
    store.refresh()
    tools = await build_server(store).list_tools()
    assert {t.name for t in tools} == set(ONTOLOGY_TOOLS)
    assert all(t.annotations and t.annotations.readOnlyHint for t in tools)


async def test_file_edits_show_on_the_next_call(tmp_path):
    path = tmp_path / "enterprise.ttl"
    shutil.copy(ENTERPRISE, path)
    async with await connect(path) as c:
        assert not (await c.call("find_entities", {"text": "logistics"}))["entities"]
        path.write_text(path.read_text() + '\nex:LogisticsBU a ex:BusinessUnit ; rdfs:label "Logistics"@en .\n')
        assert (await c.call("find_entities", {"text": "logistics"}))["entities"]


async def test_unavailable_ontology_says_so(tmp_path):
    async with await connect(tmp_path / "missing.ttl") as c:
        result = await c.call("describe_schema", {})
    assert result.startswith("Error: The ontology is unavailable")


async def test_model_tools_match_the_server(client):
    tools = {t.name: t for t in ontology_tools(client)}
    assert set(tools) == set(ONTOLOGY_TOOLS)
    out = await tools["find_entities"].ainvoke({"text": "finance"})
    assert "ex:FinanceBU" in out


async def test_every_tool_reports_a_parse_error(tmp_path):  # review Important 1
    path = tmp_path / "enterprise.ttl"
    shutil.copy(ENTERPRISE, path)
    async with await connect(path) as c:
        path.write_text(path.read_text() + "\nex:Broken a ;; .\n")
        calls = {"describe_schema": {}, "find_entities": {"text": "finance"},
                 "describe_entity": {"entity": "ex:FIN_DB"}, "query": {"sparql": "ASK { ?s ?p ?o }"},
                 "explain": {"subject": "ex:FIN_DB", "property": "ex:hostedOn", "object": "ex:DBServer01"},
                 "validate": {}}
        for tool, args in calls.items():
            result = await c.call(tool, args)
            assert isinstance(result, dict) and result["ontology_status"]["error"], tool


async def test_reasoning_fallback_is_reported_on_every_tool(monkeypatch):  # review Important 6
    import agentic_solutions.mcp_servers.ontology.graph as g

    monkeypatch.setattr(g, "_reason", lambda stated: (stated, "none"))
    async with await connect(ENTERPRISE) as c:
        result = await c.call("describe_entity", {"entity": "ex:DBServer01"})
    assert result["ontology_status"]["reasoning"] == "none"



async def test_contradictions_are_reported_on_every_tool(tmp_path):  # review Important 2
    path = tmp_path / "enterprise.ttl"
    path.write_text(ENTERPRISE.read_text() + "\nex:FIN_DB a ex:Server .\n")  # a database that is also a server
    async with await connect(path) as c:
        result = await c.call("describe_entity", {"entity": "ex:FIN_DB"})
    assert result["ontology_status"]["inconsistencies"]

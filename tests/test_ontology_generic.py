"""The ontology server and the agent's tools work on any ontology and name none."""
from pathlib import Path

import pytest

from agentic_solutions.common.mcp_client import InProcessMcpClient
from agentic_solutions.mcp_servers.ontology.graph import OntologyStore
from agentic_solutions.mcp_servers.ontology.server import build_server

pytestmark = pytest.mark.anyio
FAMILY = Path("tests/fixtures/family.ttl")
GENERIC_FILES = [*Path("src/agentic_solutions/mcp_servers/ontology").glob("*.py"),
                 Path("src/agentic_solutions/agents/knowledge_graph_agent/ontology.py"),
                 Path("src/agentic_solutions/agents/knowledge_graph_agent/graph.py")]  # the system prompt
# Terms only the shipped ontology uses. Ordinary words ("supports", "server") are fine.
SHIPPED_TERMS = ["ex:", "example.com/enterprise", "BusinessUnit", "impactsBusinessUnit", "hostedOn", "dependsOn",
                 "DBServer01", "FIN_DB"]


@pytest.mark.parametrize("path", GENERIC_FILES, ids=lambda p: p.name)
def test_generic_code_names_no_shipped_term(path):
    text = path.read_text(encoding="utf-8")
    assert [t for t in SHIPPED_TERMS if t in text] == []


async def test_every_tool_runs_on_an_unrelated_ontology():
    store = OntologyStore(FAMILY)
    store.refresh()
    async with InProcessMcpClient(build_server(store), unavailable="Error: unavailable") as c:
        schema = await c.call("describe_schema", {})
        assert "fam:ancestorOf" in {p["name"] for p in schema["properties"]}
        assert (await c.call("find_entities", {"text": "grace"}))["entities"][0]["name"] == "fam:Grace"
        assert (await c.call("describe_entity", {"entity": "Iris"}))["entity"] == "fam:Iris"
        rows = await c.call("query", {"sparql": "SELECT ?a WHERE { ?a fam:ancestorOf fam:Iris } ORDER BY ?a"})
        assert [r["a"] for r in rows["rows"]] == ["fam:Grace", "fam:Henry"]
        why = await c.call("explain", {"subject": "Grace", "property": "fam:ancestorOf", "object": "Iris"})
        assert why["inferred"] is True
        assert (await c.call("validate", {}))["conforms"] is True

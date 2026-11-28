"""The ontology overview endpoint: only for patterns that declare one, and never a 500."""
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver

from agentic_solutions.mcp_servers.ontology.graph import OntologyStore
from agentic_solutions.web import app as app_module
from agentic_solutions.web.app import create_app
from agentic_solutions.web.config import Settings
from fakes import make_guard

FAMILY = Path("tests/fixtures/family.ttl")


def make_client(tmp_path):
    settings = Settings(session_secret="test-secret", offline_latency_scale=0, checkpoint_db=":memory:",
                        erp_db=str(tmp_path / "erp.sqlite"), erp_approval_secret="secret")
    return TestClient(create_app(settings, checkpointer=InMemorySaver(), guard=make_guard()))


def test_detail_flags_overview(client):
    assert client.get("/api/patterns/knowledge_graph").json()["overview"] is True
    assert client.get("/api/patterns/rag").json()["overview"] is False


def test_overview_payload(client):
    r = client.get("/api/patterns/knowledge_graph/overview")
    assert r.status_code == 200
    assert r.json()["entities"] == 130
    assert r.headers["cache-control"] == "no-store"


def test_overview_404_for_other_patterns(client):
    assert client.get("/api/patterns/rag/overview").status_code == 404
    assert client.get("/api/patterns/nope/overview").status_code == 404


def test_overview_reports_broken_file(tmp_path, monkeypatch):  # Review Focus 3
    path = tmp_path / "family.ttl"
    shutil.copy(FAMILY, path)

    def open_store(settings):
        store = OntologyStore(path)
        store.refresh()
        return store

    monkeypatch.setattr(app_module, "_open_ontology_store", open_store)
    with make_client(tmp_path) as c:
        assert c.get("/api/patterns/knowledge_graph/overview").json()["error"] is None
        path.write_text(path.read_text(encoding="utf-8") + "\nfam:Broken a ;; .\n", encoding="utf-8")
        r = c.get("/api/patterns/knowledge_graph/overview")
    assert r.status_code == 200
    assert "parse" in r.json()["error"].lower()
    assert r.json()["nodes"]


def test_overview_when_store_unavailable(tmp_path, monkeypatch):
    def fail(settings):
        raise RuntimeError("no ontology")

    monkeypatch.setattr(app_module, "_open_ontology_store", fail)
    with make_client(tmp_path) as c:
        r = c.get("/api/patterns/knowledge_graph/overview")
    assert r.status_code == 200
    assert r.json()["error"] == "The ontology is not available."
    assert r.json()["nodes"] == [] and r.json()["entities"] == 0

"""The ontology overview: every entity and stated relation, laid out in a column per class."""
import inspect
import shutil
from collections import Counter
from pathlib import Path

from rdflib import RDF

from agentic_solutions.mcp_servers.ontology import overview
from agentic_solutions.mcp_servers.ontology.graph import OntologyStore
from agentic_solutions.mcp_servers.ontology.overview import build_overview

ENTERPRISE = Path("src/agentic_solutions/mcp_servers/ontology/ontologies/enterprise.ttl")
FAMILY = Path("tests/fixtures/family.ttl")


def loaded(path):
    store = OntologyStore(path)
    store.refresh()
    return store


def test_family_overview_entities_and_edges():
    store = loaded(FAMILY)
    data = build_overview(store)
    classes = store.defined_classes()
    typed = {s for s, _, c in store.stated.triples((None, RDF.type, None)) if c in classes}
    assert data["entities"] == len(typed) == len(data["nodes"])
    ids = {n["id"] for n in data["nodes"]}
    names = {store.compact(p).split(":")[-1] for p in store.defined_properties()}
    assert data["edges"]
    for e in data["edges"]:
        assert e["source"] in ids and e["target"] in ids
        assert e["label"] in names
    assert all(e["label"] != "ancestorOf" for e in data["edges"])  # inferred only, never stated
    assert data["too_large"] is False and data["error"] is None


def test_cycles_and_self_loops_terminate():  # Review Focus 1
    data = build_overview(loaded(FAMILY))
    assert sorted(c["column"] for c in data["classes"]) == list(range(len(data["classes"])))


def test_unlabelled_and_doubly_typed_entity(tmp_path):  # Review Focus 5
    path = tmp_path / "family.ttl"
    shutil.copy(FAMILY, path)
    with path.open("a", encoding="utf-8") as f:
        f.write("\nfam:Zed a fam:Man, fam:Person .\n")
    data = build_overview(loaded(path))
    zed = [n for n in data["nodes"] if n["id"] == "fam:Zed"]
    assert len(zed) == 1
    assert zed[0]["label"] == "fam:Zed"
    assert zed[0]["cls"] == "fam:Man"  # .../family#Man sorts before .../family#Person


def test_empty_ontology(tmp_path):  # Review Focus 2
    path = tmp_path / "empty.ttl"
    path.write_text("@prefix owl: <http://www.w3.org/2002/07/owl#> .\n"
                    "@prefix e: <http://example.org/e#> .\ne:Thing a owl:Class .\n", encoding="utf-8")
    data = build_overview(loaded(path))
    assert data["nodes"] == [] and data["edges"] == [] and data["too_large"] is False


def test_limit():
    data = build_overview(loaded(FAMILY), limit=3)
    assert data["too_large"] is True
    assert data["nodes"] == [] and data["edges"] == []
    assert sum(c["count"] for c in data["classes"]) == data["entities"] > 3


def test_enterprise_overview():
    store = loaded(ENTERPRISE)
    data = build_overview(store)
    assert data["entities"] == 130 and len(data["edges"]) == 194
    assert len(data["classes"]) == 6
    assert sorted(c["column"] for c in data["classes"]) == list(range(6))
    assert next(c for c in data["classes"] if c["label"] == "Table")["column"] == 0
    rows = {}
    for n in data["nodes"]:
        rows.setdefault(n["cls"], []).append(n["row"])
    counts = Counter(n["cls"] for n in data["nodes"])
    for cls, r in rows.items():
        assert sorted(r) == list(range(counts[cls]))


def test_no_ontology_names_in_code():
    source = inspect.getsource(overview)
    for word in ("enterprise", "fam:", "ex:", "Table", "Server"):
        assert word not in source, word

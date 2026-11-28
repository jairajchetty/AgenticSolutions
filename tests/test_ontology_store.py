"""The ontology store: stated and OWL 2 RL inferred graphs, reloaded when the file changes."""
import shutil
from pathlib import Path

import pytest
from rdflib import OWL, RDF, RDFS, Namespace, URIRef

from agentic_solutions.mcp_servers.ontology.graph import OntologyStore

ENTERPRISE = Path("src/agentic_solutions/mcp_servers/ontology/ontologies/enterprise.ttl")
FAMILY = Path("tests/fixtures/family.ttl")
EX = Namespace("http://example.com/enterprise#")
FAM = Namespace("http://example.org/family#")


def loaded(path):
    store = OntologyStore(path)
    store.refresh()
    return store


def test_enterprise_infers_the_file_comment():
    store = loaded(ENTERPRISE)
    fact = (EX.DBServer01, EX.impactsBusinessUnit, EX.FinanceBU)
    assert fact in store.inferred and fact not in store.stated
    assert store.status["reasoning"] == "owl2rl" and store.status["error"] is None


def test_family_transitive_and_inverse():
    store = loaded(FAMILY)
    assert (FAM.Grace, FAM.ancestorOf, FAM.Iris) in store.inferred
    assert (FAM.Iris, FAM.childOf, FAM.Henry) in store.inferred


def test_reload_on_change(tmp_path):
    path = tmp_path / "family.ttl"
    shutil.copy(FAMILY, path)
    store = loaded(path)
    assert (FAM.Kate, RDF.type, FAM.Woman) not in store.stated
    with path.open("a", encoding="utf-8") as f:
        f.write('\nfam:Kate a fam:Woman ; rdfs:label "Kate"@en ; fam:childOf fam:Iris .\n')
    store.refresh()
    assert (FAM.Kate, RDF.type, FAM.Woman) in store.stated
    assert (FAM.Grace, FAM.ancestorOf, FAM.Kate) in store.inferred


def test_broken_file_keeps_last_good(tmp_path):  # Review Focus 1
    path = tmp_path / "family.ttl"
    shutil.copy(FAMILY, path)
    store = loaded(path)
    path.write_text(path.read_text() + "\nfam:Broken a ;; .\n", encoding="utf-8")
    store.refresh()
    assert (FAM.Grace, FAM.parentOf, FAM.Henry) in store.stated
    assert store.available and store.status["error"] and "parse" in store.status["error"].lower()


def test_missing_file_is_unavailable(tmp_path):
    store = loaded(tmp_path / "nope.ttl")
    assert not store.available
    assert "not found" in store.status["error"].lower()


def test_reported_filter_drops_trivial_facts():
    store = loaded(ENTERPRISE)
    reported = [t for t in store.inferred if store.is_reported(t)]
    assert reported
    allowed = store.defined_properties() | {RDF.type, RDFS.label, RDFS.comment}
    for s, p, o in reported:
        assert p in allowed, p
        assert p != OWL.sameAs
        if p == RDF.type:
            assert o in store.defined_classes(), o
    assert not store.is_reported((EX.FIN_DB, RDF.type, OWL.Thing))
    assert store.is_reported((EX.DBServer01, EX.impactsBusinessUnit, EX.FinanceBU))


def test_compact_and_resolve():
    store = loaded(ENTERPRISE)
    assert store.compact(EX.FIN_DB) == "ex:FIN_DB"
    assert store.resolve("ex:FIN_DB") == EX.FIN_DB
    assert store.resolve(str(EX.FIN_DB)) == EX.FIN_DB
    assert store.resolve("finance database") == EX.FIN_DB
    with pytest.raises(ValueError, match="not found"):
        store.resolve("Nothing like this")
    assert isinstance(store.resolve("ex:FinanceBU"), URIRef)

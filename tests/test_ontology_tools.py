"""The ontology store's six operations, on the shipped ontology and on an unrelated one."""
import re
import shutil
from pathlib import Path

import pytest

from agentic_solutions.mcp_servers.ontology.graph import MAX_ROWS, OntologyStore

ENTERPRISE = Path("src/agentic_solutions/mcp_servers/ontology/ontologies/enterprise.ttl")
FAMILY = Path("tests/fixtures/family.ttl")


def loaded(path):
    store = OntologyStore(path)
    store.refresh()
    return store


@pytest.fixture(scope="module")
def ent():
    return loaded(ENTERPRISE)


@pytest.fixture(scope="module")
def fam():
    return loaded(FAMILY)


def by_name(items):
    return {i["name"]: i for i in items}


# ---------------------------------------------------------------- schema

def test_schema_lists_classes_and_properties_with_characteristics(ent):
    schema = ent.schema()
    assert schema["ontology"]["label"] == "Enterprise IT dependency ontology"
    classes = by_name(schema["classes"])
    assert {"ex:Server", "ex:Database", "ex:Table", "ex:BusinessUnit"} <= set(classes)
    assert classes["ex:Database"]["instances"] == 14
    props = by_name(schema["properties"])
    assert props["ex:supports"]["transitive"] is True
    assert props["ex:supports"]["inverse"] == "ex:dependsOn"
    assert props["ex:impactsBusinessUnit"]["chain"] == ["ex:supports", "ex:ownedByBusinessUnit"]
    assert "ex:supports" in props["ex:hosts"]["superproperties"]
    assert props["ex:criticality"]["kind"] == "datatype"
    assert schema["prefixes"]["ex"] == "http://example.com/enterprise#"


def test_schema_is_generic(fam):
    props = by_name(fam.schema()["properties"])
    assert props["fam:ancestorOf"]["transitive"] is True
    assert props["fam:parentOf"]["inverse"] == "fam:childOf"


# ---------------------------------------------------------------- find / describe / resolve

def test_find_is_case_insensitive(ent):
    names = {e["name"] for e in ent.find("FINANCE")}
    assert {"ex:FinanceBU", "ex:FIN_DB"} <= names


def test_describe_marks_stated_and_inferred(ent):
    d = ent.describe("ex:DBServer01")
    out = {(f["property"], f["value"]): f["inferred"] for f in d["outgoing"]}
    assert out[("ex:impactsBusinessUnit", "ex:FinanceBU")] is True
    incoming = {(f["subject"], f["property"]): f["inferred"] for f in d["incoming"]}
    assert incoming[("ex:FIN_DB", "ex:hostedOn")] is False
    assert {"type": "ex:Server", "inferred": False} in d["types"]


def test_resolve_labels_and_ambiguity(tmp_path):  # Review Focus 3
    store = loaded(ENTERPRISE)
    assert store.describe("finance")["entity"] == "ex:FinanceBU"
    path = tmp_path / "dup.ttl"
    path.write_text(ENTERPRISE.read_text() + '\nex:FinanceTeam a ex:BusinessUnit ; rdfs:label "Finance"@en .\n')
    dup = loaded(path)
    with pytest.raises(ValueError, match="several") as err:
        dup.describe("Finance")
    assert "ex:FinanceBU" in str(err.value) and "ex:FinanceTeam" in str(err.value)


# ---------------------------------------------------------------- query

Q = "PREFIX ex: <http://example.com/enterprise#> SELECT ?u WHERE { ex:DBServer01 ex:impactsBusinessUnit ?u }"


def test_select_uses_inferred_graph_by_default(ent):
    assert {"u": "ex:FinanceBU"} in ent.query(Q)["rows"]
    assert ent.query(Q, inferred=False)["rows"] == []
    assert ent.query("PREFIX ex: <http://example.com/enterprise#> ASK { ex:FIN_DB ex:supports ex:FinanceERP }") == {
        "boolean": True}


def test_rows_are_capped(tmp_path):
    path = tmp_path / "big.ttl"
    path.write_text(FAMILY.read_text() + "".join(f'\nfam:P{i} a fam:Person ; rdfs:label "P{i}"@en .' for i in range(250)))
    result = loaded(path).query("PREFIX fam: <http://example.org/family#> SELECT ?p WHERE { ?p a fam:Person }")
    assert len(result["rows"]) == MAX_ROWS and result["truncated"] is True


@pytest.mark.parametrize("sparql", [
    "PREFIX ex: <http://example.com/enterprise#> INSERT DATA { ex:a ex:b ex:c }",
    "DELETE WHERE { ?s ?p ?o }",
    "SELECT * WHERE { SERVICE <http://example.org/sparql> { ?s ?p ?o } }",
    "SELECT * WHERE { ?s ?p ?o } #" + "x" * 6000,
])
def test_query_rejections(ent, sparql):  # Review Focus 2
    with pytest.raises(ValueError):
        ent.query(sparql)


# ---------------------------------------------------------------- explain

def test_explain_an_inferred_fact(ent):
    e = ent.explain("ex:DBServer01", "ex:impactsBusinessUnit", "ex:FinanceBU")
    assert e["holds"] is True and e["inferred"] is True
    assert [(s["subject"], s["property"], s["object"], s["reversed"]) for s in e["path"]] == [
        ("ex:FIN_DB", "ex:hostedOn", "ex:DBServer01", True),
        ("ex:FIN_DB", "ex:supportsApplication", "ex:FinanceERP", False),
        ("ex:FinanceERP", "ex:ownedByBusinessUnit", "ex:FinanceBU", False)]
    text = " ".join(e["axioms"])
    for needle in ("inverse", "sub-property", "transitive", "chain"):
        assert needle in text, needle


def test_explain_plain_answers(ent):  # Review Focus 4
    stated = ent.explain("ex:FIN_DB", "ex:hostedOn", "ex:DBServer01")
    assert stated["holds"] is True and stated["inferred"] is False and len(stated["path"]) == 1
    false = ent.explain("ex:FinanceERP", "ex:impactsBusinessUnit", "ex:FinanceBU")
    assert false["holds"] is False and false["path"] == []


def test_explain_is_generic(fam):
    e = fam.explain("Grace", "fam:ancestorOf", "Iris")
    assert e["holds"] and e["inferred"] and len(e["path"]) == 2


# ---------------------------------------------------------------- validate

def test_validate(ent, tmp_path):
    shipped = ent.validate()  # the shipped file has three deliberate gaps (test_enterprise_ontology)
    assert shipped["shapes"] == 4 and shipped["conforms"] is False and len(shipped["violations"]) == 3
    path = tmp_path / "broken.ttl"
    path.write_text(re.sub(r"\n\s*ex:hostedOn ex:DBServer01 \.", " .", ENTERPRISE.read_text(), count=1))
    result = loaded(path).validate()
    assert "ex:FIN_DB" in [v["focus"] for v in result["violations"]] and len(result["violations"]) == 4


def test_validate_without_shapes(tmp_path):  # Review Focus 5
    path = tmp_path / "noshapes.ttl"
    shutil.copy(FAMILY, path)
    path.write_text(path.read_text().split("fam:PersonShape")[0])
    assert loaded(path).validate() == {"shapes": 0, "conforms": None, "violations": [],
                                       "note": "No SHACL shapes are defined."}


# ---------------------------------------------------------------- review fixes

def write(tmp_path, name, text):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return loaded(path)


PEOPLE = """@prefix : <http://example.org/p#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix sh: <http://www.w3.org/ns/shacl#> .
:Service a owl:Class . :Thing2 a owl:Class .
:knows a owl:ObjectProperty , owl:SymmetricProperty .
:bob :knows :alice . :alice a :Thing2 .
:bob :likes :carol .
:api a :Service .
"""


def test_queries_naming_a_service_class_or_variable_are_allowed(tmp_path):  # review Important 2
    store = write(tmp_path, "p.ttl", PEOPLE)
    assert store.query("SELECT ?x WHERE { ?x a :Service }")["rows"] == [{"x": ":api"}]
    assert store.query("SELECT ?service WHERE { ?service a :Service }")["rows"] == [{"service": ":api"}]
    with pytest.raises(ValueError, match="SERVICE"):
        store.query("SELECT * WHERE { SERVICE <http://example.org/sparql> { ?s ?p ?o } }")


def test_undeclared_predicates_and_rdf_type_resolve(tmp_path):  # review Important 3
    store = write(tmp_path, "p.ttl", PEOPLE)
    assert store.explain(":bob", ":likes", ":carol")["holds"] is True
    fam = loaded(FAMILY)
    e = fam.explain("Grace", "rdf:type", "fam:Person")
    assert e["holds"] and e["inferred"]
    assert any("sub-class" in a for a in e["axioms"])


def test_explain_covers_symmetric_and_says_why_without_a_path(tmp_path):  # review Important 4
    store = write(tmp_path, "p.ttl", PEOPLE)
    e = store.explain(":alice", ":knows", ":bob")
    assert e["inferred"] and any("symmetric" in a for a in e["axioms"])
    assert e["note"]
    assert store.explain(":bob", ":knows", ":carol")["note"].startswith("This fact does not hold")
    assert "stated" in store.explain(":bob", ":knows", ":alice")["note"]


def test_property_shapes_count_as_shapes(tmp_path):  # review minor 3, raised
    store = write(tmp_path, "p.ttl", PEOPLE + """
:LabelShape a sh:PropertyShape ; sh:targetClass :Service ; sh:path rdfs:label ; sh:minCount 1 .
""")
    result = store.validate()
    assert result["shapes"] == 1 and result["conforms"] is False
    none = loaded(FAMILY.with_name("family.ttl"))  # has shapes; the no-shape note is checked below
    assert none.validate()["shapes"] == 1
    bare = write(tmp_path, "bare.ttl", PEOPLE)
    assert bare.validate()["note"] == "No SHACL shapes are defined."


def test_one_query_at_a_time_after_a_timeout(tmp_path, monkeypatch):  # review Important 5
    import agentic_solutions.mcp_servers.ontology.graph as g

    big = FAMILY.read_text() + "".join(f'\nfam:Q{i} a fam:Person ; rdfs:label "Q{i}"@en .' for i in range(80))
    store = write(tmp_path, "big.ttl", big)
    monkeypatch.setattr(g, "QUERY_TIMEOUT_S", 0.05)
    slow = "SELECT (COUNT(*) AS ?n) WHERE { ?a a fam:Person . ?b a fam:Person . ?c a fam:Person }"
    with pytest.raises(ValueError, match="longer than"):
        store.query(slow)
    with pytest.raises(ValueError, match="still running"):
        store.query("ASK { ?s ?p ?o }")


def test_reasoner_limit_is_shorter_than_the_client_timeout():  # review Important 5
    from agentic_solutions.common.mcp_client import TIMEOUT_S
    from agentic_solutions.mcp_servers.ontology.graph import REASON_TIMEOUT_S

    assert REASON_TIMEOUT_S <= TIMEOUT_S - 10


# ---------------------------------------------------------------- aliases

def test_find_matches_aliases_and_every_label():  # Review Focus 2
    store = loaded(FAMILY)
    assert [e["name"] for e in store.find("hank")] == ["fam:Henry"]
    assert [e["name"] for e in store.find("smith")] == ["fam:Iris"]
    assert "Hank" in store.find("hank")[0]["aliases"]


def test_resolve_accepts_aliases():
    d = loaded(FAMILY).describe("Hank")
    assert d["entity"] == "fam:Henry" and "Hank" in d["aliases"]
    assert loaded(FAMILY).describe("iris smith")["entity"] == "fam:Iris"


def test_shared_alias_is_ambiguous(tmp_path):  # Review Focus 1
    path = tmp_path / "family.ttl"
    path.write_text(FAMILY.read_text() + '\nfam:Jack skos:altLabel "Hank"@en .\n')
    with pytest.raises(ValueError, match="several") as err:
        loaded(path).describe("Hank")
    assert "fam:Henry" in str(err.value) and "fam:Jack" in str(err.value)


def test_skos_is_not_listed_as_an_ontology_property():
    names = {p["name"] for p in loaded(FAMILY).schema()["properties"]}
    assert not any(n.startswith("skos:") for n in names), names


def test_skos_relations_stay_visible(tmp_path):  # review Important 1
    store = write(tmp_path, "taxonomy.ttl", """@prefix t: <http://example.org/t#> .
@prefix skos: <http://www.w3.org/2004/02/skos/core#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
t:Animal a owl:Class . t:Dog a t:Animal ; skos:prefLabel "Dog"@en ; skos:broader t:Mammal .
t:Mammal a t:Animal ; skos:prefLabel "Mammal"@en .
""")
    d = store.describe("Dog")  # found by skos:prefLabel
    assert {"property": "skos:broader", "value": "t:Mammal", "inferred": False} in d["outgoing"]
    assert "skos:broader" in {p["name"] for p in store.schema()["properties"]}
    assert "skos:prefLabel" not in {p["name"] for p in store.schema()["properties"]}


def test_contradictions_are_reported(tmp_path):  # review Important 2
    store = write(tmp_path, "clash.ttl", """@prefix : <http://example.org/c#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
:A a owl:Class . :B a owl:Class . [] a owl:AllDisjointClasses ; owl:members ( :A :B ) .
:x a :A , :B .
""")
    assert store.status["inconsistencies"] and "Disjoint" in store.status["inconsistencies"][0]
    assert loaded(FAMILY).status["inconsistencies"] == []

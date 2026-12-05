"""The shipped enterprise ontology: business processes and a realistic example estate."""
import subprocess
import time
from pathlib import Path

import pytest
from rdflib import OWL, RDF, Namespace

from agentic_solutions.mcp_servers.ontology.graph import OntologyStore

PATH = Path("src/agentic_solutions/mcp_servers/ontology/ontologies/enterprise.ttl")
EX = Namespace("http://example.com/enterprise#")


@pytest.fixture(scope="module")
def store():
    s = OntologyStore(PATH)
    s.refresh()
    return s


def rows(store, sparql):
    return store.query(sparql)["rows"]


def test_original_content_unchanged():
    original = subprocess.run(["git", "show", "main~0:" + PATH.as_posix()], capture_output=True, text=True,
                              check=True).stdout
    original = original.split("#################################################\n# Instance data")[0]
    assert PATH.read_text(encoding="utf-8").startswith(original.split("ex:FinanceBU a ex:BusinessUnit")[0])
    assert "ex:TableShape a sh:NodeShape" in PATH.read_text(encoding="utf-8")


@pytest.mark.parametrize("cls,low,high", [("BusinessUnit", 6, 6), ("BusinessProcess", 10, 10),
                                          ("EnterpriseApplication", 18, 18), ("Server", 24, 24),
                                          ("Database", 14, 14), ("Table", 55, 65)])
def test_counts(store, cls, low, high):
    n = len(set(store.stated.subjects(RDF.type, EX[cls])))
    assert low <= n <= high, (cls, n)


def test_shared_table_reaches_three_processes_in_two_units(store):  # Review Focus 3
    found = rows(store, "SELECT DISTINCT ?p ?u WHERE { ex:CustomerMaster ex:impactsProcess ?p . "
                        "?p ex:processOwnedBy ?u }")
    assert len({r["p"] for r in found}) >= 3 and len({r["u"] for r in found}) >= 2
    assert len(found) == len({(r["p"], r["u"]) for r in found})


def test_single_point_of_failure(store):
    units = {r["u"] for r in rows(store, "SELECT DISTINCT ?u WHERE { ex:DBServer01 ex:impactsBusinessUnit ?u }")}
    assert len(units) >= 4, units


def test_an_isolated_test_server(store):
    isolated = rows(store, 'SELECT ?s WHERE { ?s a ex:Server ; ex:environment "test" . '
                           'FILTER NOT EXISTS { ?s ex:impactsProcess ?p } }')
    assert isolated


def test_the_owners_question_is_answerable(store):
    procs = rows(store, "SELECT DISTINCT ?p WHERE { ex:SupplierInvoices ex:impactsProcess ?p }")
    assert procs


def test_no_process_is_an_it_asset(store):  # Review Focus 5
    leaked = rows(store, "SELECT ?p WHERE { ?p a ex:BusinessProcess , ex:ITAsset }")
    assert leaked == []
    assert not set(store.inferred.subjects(RDF.type, OWL.Nothing))
    assert store.status["inconsistencies"] == []  # owlrl reports clashes as messages, not owl:Nothing


def test_validate_reports_the_three_gaps(store):
    result = store.validate()
    assert result["conforms"] is False
    assert sorted(v["focus"] for v in result["violations"]) == ["ex:AccessManagement", "ex:LEGACY_DB",
                                                                 "ex:LegacyBilling"]


def test_explain_on_the_unhosted_database_table(store):  # Review Focus 4
    e = store.explain("ex:LEGACY_INVOICES", "ex:impactsProcess", "ex:OrderToCash")
    assert e["holds"] and e["inferred"] and e["path"]


def test_aliases_resolve(store):
    assert store.describe("dbsrv01")["entity"] == "ex:DBServer01"
    assert store.describe("GL")["entity"] == "ex:GeneralLedger"


def test_loads_fast():
    started = time.monotonic()
    s = OntologyStore(PATH)
    s.refresh()
    assert time.monotonic() - started < 2.0 and s.status["reasoning"] == "owl2rl"


def test_a_table_is_used_by_the_applications_its_database_supports(store):
    apps = {r["a"] for r in rows(store, "SELECT ?a WHERE { ex:CRM_ACCOUNTS ex:usedByApplication ?a }")}
    assert apps == {"ex:CRM"}, apps
    procs = {r["p"] for r in rows(store, "SELECT DISTINCT ?p WHERE { ex:CRM_ACCOUNTS ex:impactsProcess ?p }")}
    assert {"ex:OrderToCash", "ex:CustomerSupport"} <= procs, procs
    units = {r["u"] for r in rows(store, "SELECT DISTINCT ?u WHERE { ex:CRM_ACCOUNTS ex:impactsBusinessUnit ?u }")}
    assert "ex:SalesBU" in units, units


def test_every_table_in_a_supporting_database_reaches_an_application(store):
    orphans = rows(store, "SELECT ?t WHERE { ?t a ex:Table ; ex:belongsToDatabase ?d . "
                          "?d ex:supportsApplication ?a . FILTER NOT EXISTS { ?t ex:usedByApplication ?x } }")
    assert orphans == []


def test_explain_names_the_table_rule(store):
    e = store.explain("ex:CRM_ACCOUNTS", "ex:usedByApplication", "ex:CRM")
    assert e["holds"] and e["inferred"]
    assert any("belongsToDatabase" in a and "supportsApplication" in a for a in e.get("axioms", [])), e

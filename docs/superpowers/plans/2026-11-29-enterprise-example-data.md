# Enterprise Example Data Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Extend the shipped enterprise ontology with business processes and about 200 realistic individuals, teach the generic tools to read aliases (`skos:altLabel`), and replace the Knowledge Graph samples with four that show the graph's value.

**Architecture:**
- **Data:** the schema additions and the data are appended to `mcp_servers/ontology/ontologies/enterprise.ttl`. The owner's original content is kept byte for byte at the top. A one-off generator (scratchpad only) writes the data section.
- **Tools:** `OntologyStore.find`, `resolve` and `describe` read every `rdfs:label` and `skos:altLabel`.
- **Studio:** the offline script and the samples are rewritten.

**Tech Stack:** Python 3.14, rdflib, owlrl, pyshacl, pytest.

**Spec:** `docs/superpowers/specs/2026-11-29-enterprise-ontology-example-data-design.md`

## Global Constraints

- **OWL 2 RL only,** in the owner's style.
- **`ex:supportsProcess` must not be a sub-property of `ex:supports`.** A test checks that no `ex:BusinessProcess` is inferred to be an `ex:ITAsset`.
- **The owner's original content** (everything up to and including the `ex:TableShape` block) is unchanged. A test compares it with the version in `main`.
- **Naming:** generic system names, with no vendor or product names. Fictional company.
- **Speed:** the shipped file loads and reasons in under 2 s.
- **Generic tools:** the tool changes name no shipped term. `test_ontology_generic.py` must still pass.
- **Desktop-only:** checks at 1440 px. Copy follows the README's Writing Guidelines.
- **Commits:** end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **An alias shared by two entities** (two servers both labelled "db server"): `resolve` lists both rather than picking one. Tested in Task 1.
2. **An entity with several `rdfs:label`s:** `find_entities` matches any of them, and `describe_entity` shows them all. Tested in Task 1.
3. **A process reached through two different applications:** listed once, not twice, in query results that use `DISTINCT`. The offline script uses `DISTINCT`. Tested in Task 3.
4. **The deliberate gap "database not hosted":** `explain` still answers for its table without crashing on the missing hosting link. Tested in Task 2.
5. **A future edit that drops the `supportsProcess` domain:** the "no process is an IT asset" test still guards against the range leak. Tested in Task 2.

---

### Task 1: Aliases in the generic tools

**Files:**
- Modify: `src/agentic_solutions/mcp_servers/ontology/graph.py` (`find`, `resolve`, `describe` and `label`, plus a new `names(term) -> list[str]`)
- Modify: `tests/fixtures/family.ttl`: give Henry `skos:altLabel "Hank"@en`, and give Iris a second `rdfs:label "Iris Smith"@en`
- Test: `tests/test_ontology_tools.py`

**Interfaces:**
- Produces:
  - `OntologyStore.names(term) -> list[str]`: all of an entity's `rdfs:label` and `skos:altLabel` values, labels first and sorted within each kind.
  - `describe()` gains `"aliases": [...]`: names other than the first label.
  - `find()` items gain `"aliases"`.

- [ ] **Step 1: Write the failing tests:**
  - `test_find_matches_aliases_and_every_label`: `find("hank")` returns `fam:Henry`, and `find("smith")` returns `fam:Iris`. (Review Focus 2)
  - `test_resolve_accepts_aliases`: `describe("Hank")["entity"] == "fam:Henry"`, and its `aliases` includes "Hank".
  - `test_shared_alias_is_ambiguous(tmp_path)`: give two family members the same `skos:altLabel`. `resolve` raises an error listing both. (Review Focus 1)

- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_ontology_tools.py -q`.
  Expected: the three new tests FAIL.

- [ ] **Step 3: Implement.**
  - Use `rdflib.namespace.SKOS.altLabel`.
  - `resolve` matches the text against `names()`, case-insensitively, plus the local name, as it does now.
  - `label()` keeps returning the first `rdfs:label`.

- [ ] **Step 4: Run** `.venv/bin/python -m pytest tests/test_ontology_tools.py tests/test_ontology_generic.py tests/test_ontology_store.py -q`.
  Expected: PASS.

- [ ] **Step 5: Commit** with the message "Ontology tools: find and resolve entities by any label or alias".

---

### Task 2: Schema extension and example data

**Files:**
- Modify: `src/agentic_solutions/mcp_servers/ontology/ontologies/enterprise.ttl`: append the schema additions and the data, keeping the original content
- Create, scratchpad only: `<scratchpad>/kgdata/generate.py`, a deterministic generator whose output section is pasted in
- Test: `tests/test_enterprise_ontology.py`

**Interfaces:**
- Produces (in the Turtle file):
  - **Schema:** `ex:BusinessProcess`, `ex:usedByApplication` (with its inverse `ex:usesTable`), `ex:supportsProcess`, `ex:ownsProcess` and `ex:processOwnedBy`, `ex:impactsProcess` and `ex:ProcessShape`, as in spec §3.
  - **Data:** the spec §4 counts and the deliberate gaps.
  - **Named individuals the samples rely on:**
    - `ex:CustomerMaster`, a table shared by at least three applications;
    - `ex:DBServer01`, the existing server, with the alias `dbsrv01` and hosting at least four databases;
    - `ex:WebShop`, an application;
    - at least two high-criticality applications on a single server.

- [ ] **Step 1: Write the failing tests** in `tests/test_enterprise_ontology.py`, loading the shipped file with `OntologyStore`:
  - `test_original_content_unchanged`: the file starts with the exact text of `git show main:src/agentic_solutions/mcp_servers/ontology/ontologies/enterprise.ttl`, read in the test through `subprocess`.
  - `test_counts`: 6 business units, 10 processes, 18 applications, 24 servers, 14 databases, and 55–65 tables, by type.
  - `test_shared_table_reaches_three_processes_in_two_units`: `SELECT DISTINCT ?p ?u WHERE { ex:CustomerMaster ex:impactsProcess ?p . ?p ex:processOwnedBy ?u }` gives at least 3 processes and 2 units. (Review Focus 3: the processes are distinct)
  - `test_single_point_of_failure`: `ex:DBServer01 ex:impactsBusinessUnit ?u` gives at least 4 units.
  - `test_an_isolated_test_server`: at least one server with `ex:environment "test"` has no `ex:impactsProcess`.
  - `test_no_process_is_an_it_asset` (Review Focus 5): no `ex:BusinessProcess` is an inferred `ex:ITAsset`, and nothing is inferred `owl:Nothing`.
  - `test_validate_reports_the_three_gaps`: exactly 3 violations, focused on the application without an owner, the unhosted database and the process without an owner.
  - `test_explain_on_the_unhosted_database_table` (Review Focus 4): `explain` on a table of the unhosted database, for an inferred `impactsProcess`, holds and returns a path with no error.
  - `test_aliases_resolve`: `describe("dbsrv01")["entity"] == "ex:DBServer01"`.
  - `test_loads_fast`: load plus reasoning takes under 2.0 s.

- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_enterprise_ontology.py -q`.
  Expected: FAIL.

- [ ] **Step 3: Write the schema additions by hand,** under a header `# Business processes (added 2026-11-29)`. Then write the generator, run it, and append its output under `# Example data (generated 2026-11-29; edit freely)`.
  - **Generator:** deterministic, with no randomness. It writes one block per entity, grouped by kind, with comments.
  - **Shapes:** the shipped `ApplicationShape` and `DatabaseShape` targets apply to the new data, so every application gets an owner and every database a host, except the three deliberate gaps.

- [ ] **Step 4: Run** `.venv/bin/python -m pytest tests/test_enterprise_ontology.py tests/test_ontology_tools.py tests/test_ontology_server.py -q`.
  Expected: PASS. Fix any existing test that assumed the old instance counts, keeping its intent, and ledger a ruling for each.

- [ ] **Step 5: Commit** with the message "Enterprise ontology: business processes and a realistic example estate".

---

### Task 3: New samples, offline script and Guide

**Files:**
- Modify: `src/agentic_solutions/web/registry.py`: the `knowledge_graph` samples become the four from spec §6
- Modify: `src/agentic_solutions/web/offline/scripts.py`: `KNOWLEDGE_GRAPH_SAMPLES` and `_kg_step`, rewritten for the four samples. They follow tool results; queries use `DISTINCT`.
- Modify: `src/agentic_solutions/agents/knowledge_graph_agent/explanation.md`: "Try this" covers the four samples
- Modify: `tests/test_knowledge_graph_offline.py`: replace the per-sample tests

**Interfaces:**
- Consumes: the Task 2 individuals (`ex:CustomerMaster`, `ex:DBServer01` with the alias `dbsrv01`, `ex:WebShop`).

- [ ] **Step 1: Write the failing offline tests:**
  - `test_table_change_sample`: the answer names at least 3 processes. Its facts include `ex:CustomerMaster ex:impactsProcess <process> (inferred)` lines. No process appears twice. (Review Focus 3)
  - `test_server_alias_sample`: the tool calls include a `find_entities` or `describe_entity` with "dbsrv01". The answer names at least 4 business units.
  - `test_single_server_sample`: the answer lists at least 2 high-criticality applications, each with its single server among the facts.
  - `test_cost_not_modelled_sample`: the answer says the ontology doesn't model costs, and has no "Facts:".
  - `test_every_fact_comes_from_a_tool_result` and `test_impact_answer_follows_the_data`: kept, adapted to the new samples.

- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_knowledge_graph_offline.py -q`.
  Expected: FAIL.

- [ ] **Step 3: Implement** the samples, the script and the Guide's "Try this".
  - The test for whether every "Try this" input has a scripted reply must still pass.
  - The single-server query groups applications by server count: `GROUP BY ?app HAVING (COUNT(DISTINCT ?s) = 1)`, through `ex:hostedOn` with the app's criticality set to "high". Because an application can be hosted directly or through its database, ledger the hosting definition used.

- [ ] **Step 4: Run** `.venv/bin/python -m pytest -q`.
  Expected: all pass.

- [ ] **Step 5: Commit** with the message "Knowledge Graph: four samples that need the graph".

---

### Task 4: Live and browser checks

- [ ] **Step 1: Live check** on Claude Haiku and DeepSeek, with the four samples plus "Which processes break if the warehouse database server goes down?", using the scratchpad's `kglive/live.py` updated for the new questions. Record the tools used and the checks of each fact against the inferred graph. Ledger anything notable.

- [ ] **Step 2: Browser at 1440 × 900.** Run the four samples offline. Check that:
  - the answers read well;
  - the graph labels are readable after the runs;
  - there are no console errors.

  Save `images/knowledge-graph-enterprise-*.png`.

- [ ] **Step 3: Run** `.venv/bin/python -m pytest -q`.
  Expected: all pass.

- [ ] **Step 4: Commit,** if anything changed, with the message "Knowledge Graph: live and browser checks on the enterprise data".

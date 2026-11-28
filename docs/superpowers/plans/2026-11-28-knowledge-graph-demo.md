# Knowledge Graph Demo Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make Knowledge Graph a live Studio demo. A ReAct agent answers questions from any Turtle ontology through an `ontology` MCP server, which materialises the ontology's OWL 2 RL inferences and offers six generic read-only tools.

**Architecture:**
- **`OntologyStore`:** loads the file and keeps two graphs, stated and inferred (the `owlrl` closure). It reloads when the file changes and answers six generic operations.
- **Server:** a FastMCP server (`ontology`) wraps the store, and the Studio runs it in-process, like the RAG library server.
- **Agent:** `knowledge_graph_agent` is a ReAct graph that reads the schema once per conversation (forced), then queries.
- **Shared client:** the RAG library's in-process MCP client is generalised into `common/mcp_client.py`, and both demos use it.

**Tech Stack:** Python 3.14, `rdflib>=7.6`, `owlrl>=7.6`, `pyshacl>=0.40`, FastMCP, LangGraph, pytest.

**Spec:** `docs/superpowers/specs/2026-11-28-knowledge-graph-ontology-design.md`

## Global Constraints

- **Generic code:** nothing under `mcp_servers/ontology/` or in the agent's prompt and tools may name a term from the shipped ontology (`ex:`, `enterprise`, `supports`, `BusinessUnit`, …). A test enforces this (Task 3). Only `web/offline/scripts.py` may name them.
- **Reasoning:** OWL 2 RL via `owlrl.DeductiveClosure(owlrl.OWLRL_Semantics)`. No Java.
- **Read-only tools:** `readOnlyHint=True` on all six, and plain tool errors, like the library server's (`LibraryServer` pattern).
- **Query limits:** SELECT and ASK only, at most 5,000 characters, at most 200 rows (with `truncated`), and 10 s.
- **Reasoner limits:** fall back to the stated graph if the closure takes longer than 30 s or exceeds 2,000,000 triples.
- **`explain`:** a breadth-first search over stated object-property facts, in either direction, at most 6 steps.
- **Agent:** `MAX_TOOL_ROUNDS = 8`. The forced `describe_schema` is bound only while the thread has no `describe_schema` result.
- **Settings:** `ONTOLOGY_FILE` (default: the committed `mcp_servers/ontology/ontologies/enterprise.ttl`).
- **Desktop-only:** checks at 1440 px. Copy follows the README's Writing Guidelines.
- **Commits:** end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **The file edited into invalid Turtle while the app runs:** tools keep answering from the last good graph, and `ontology_status` carries the parse error. Tested in Task 1.
2. **A SPARQL query that tries to update, or uses `SERVICE` to reach the network:** rejected before it runs. Tested in Task 2.
3. **An entity name given as a label with different case, or as a full IRI instead of a prefixed name:** resolved. An ambiguous label lists the candidates. Tested in Task 2.
4. **`explain` on a fact that doesn't hold, or that is stated rather than inferred:** a plain answer ("does not hold" or "stated in the file"), not an empty path. Tested in Task 2.
5. **An ontology with no SHACL shapes:** `validate` reports "no shapes defined", not "conforms". Tested in Task 2.

---

### Task 1: The ontology store: loading, reasoning, reloading

**Files:**
- Create: `src/agentic_solutions/mcp_servers/ontology/__init__.py` and `graph.py`
- Create: `src/agentic_solutions/mcp_servers/ontology/ontologies/enterprise.ttl`, a copy of `data/ontologies/enterprise-improved.ttl`
- Create: `tests/fixtures/family.ttl`, a family ontology:
  - classes `Person`, `Woman` and `Man` (a subclass of `Person`);
  - properties `parentOf`, `childOf` (the inverse of `parentOf`) and `ancestorOf` (transitive, with `parentOf` as a sub-property);
  - 4 people over 3 generations, one with a label;
  - one SHACL shape requiring every `Person` to have an `rdfs:label`.
- Modify: `pyproject.toml`: add `rdflib>=7.6`, `owlrl>=7.6` and `pyshacl>=0.40` to the dependencies, and `"mcp_servers/ontology/ontologies/*.ttl"` to the package data.
- Test: `tests/test_ontology_store.py`

**Interfaces:**
- Produces:
  - `class OntologyStore(path: Path)`
  - `.stated: Graph` and `.inferred: Graph`, valid after `refresh()`
  - `.status: dict`, with keys `file`, `loaded_at`, `stated_triples`, `inferred_triples`, `error: str | None` and `reasoning: "owl2rl" | "none"`
  - `.refresh() -> None`: reloads when mtime or size changed. On a parse error it keeps the previous graphs and sets `status["error"]`. A missing file gives empty graphs plus an error.
  - `.available: bool`
  - `.compact(term) -> str` and `.resolve(name: str) -> URIRef`, which raises `ValueError` with candidates when a label is ambiguous and "not found" otherwise.
  - `.is_reported(triple) -> bool`, the reporting filter from spec §5.
  - `.defined_classes() -> set[URIRef]` and `.defined_properties() -> set[URIRef]`
- `REASON_TIMEOUT_S = 30` and `MAX_TRIPLES = 2_000_000`.

- [ ] **Step 1: Write the failing tests:**
  - `test_enterprise_infers_the_file_comment`: `(ex:DBServer01, ex:impactsBusinessUnit, ex:FinanceBU)` is in `inferred` and not in `stated`.
  - `test_family_transitive_and_inverse`: `ancestorOf` from grandparent to grandchild is inferred, and so is `childOf`.
  - `test_reload_on_change(tmp_path)`: copy the family file, refresh, append a new person, then refresh again. The new person is present.
  - `test_broken_file_keeps_last_good(tmp_path)` (Review Focus 1): write invalid Turtle and refresh. The old facts are still there and `status["error"]` mentions the parse problem.
  - `test_missing_file_is_unavailable(tmp_path)`.
  - `test_reported_filter_drops_trivial_facts`: no `owl:sameAs` reflexive triples, no `rdf:type owl:Thing`, and every reported predicate is defined in the ontology, or is `rdf:type`, `rdfs:label` or `rdfs:comment`.
  - `test_compact_and_resolve`:
    - `compact` gives `ex:FIN_DB`;
    - `resolve` accepts `"ex:FIN_DB"`, the full IRI, and the label `"finance database"` (case-insensitive);
    - an unknown name raises `ValueError` with "not found".

- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_ontology_store.py -q`.
  Expected: FAIL (an ImportError).

- [ ] **Step 3: Implement `graph.py`.**
  - **Parsing:** use the file's own namespace manager for `compact`.
  - **Reasoning:** `owlrl` runs on a copy of the stated graph. Check the 30 s and 2,000,000-triple limits after the closure. If either is exceeded, set `reasoning: "none"` and use the stated graph as the inferred graph.
  - **Change detection:** `refresh` compares `(st_mtime_ns, st_size)`.
  - Install the new dependencies with `.venv/bin/pip install -e .`.

- [ ] **Step 4: Run** the same command.
  Expected: PASS.

- [ ] **Step 5: Commit** with the message "Ontology store: stated and OWL 2 RL inferred graphs, reloaded on change".

---

### Task 2: The six operations

**Files:**
- Modify: `src/agentic_solutions/mcp_servers/ontology/graph.py`, adding the methods below
- Test: `tests/test_ontology_tools.py`

**Interfaces:**
- Produces, all returning plain dicts or lists and raising `ValueError` with a user-facing message:
  - `.schema() -> dict`, with keys `ontology {iri, label, version}`, `classes [...]`, `properties [...]`, `prefixes {}` and `ontology_status`, shaped as in spec §6;
  - `.find(text, limit=20) -> list[dict]`;
  - `.describe(name) -> dict`, with `{entity, label, types: [{type, inferred}], outgoing: [{property, value, inferred}], incoming: [...]}`;
  - `.query(sparql, inferred=True) -> dict`, with `{variables, rows, truncated}` for SELECT, or `{boolean}` for ASK;
  - `.explain(subject, prop, obj) -> dict`, with `{holds, inferred, path: [{subject, property, object, reversed}], axioms: [str]}`;
  - `.validate() -> dict`, with `{shapes: int, conforms: bool | None, violations: [{focus, path, message}]}`.
- `MAX_ROWS = 200`, `MAX_QUERY_CHARS = 5000` and `QUERY_TIMEOUT_S = 10`.

- [ ] **Step 1: Write the failing tests.** Each runs on both the enterprise file and the family fixture where it makes sense.
  - **schema:**
    - lists every class and property defined in the file;
    - `ex:supports` has `transitive: true` and the inverse `ex:dependsOn`;
    - `ex:impactsBusinessUnit` has `chain: ["ex:supports", "ex:ownedByBusinessUnit"]`;
    - the family `ancestorOf` shows as transitive.
  - **find:** `find("finance")` returns `ex:FinanceBU` and `ex:FIN_DB`, and is case-insensitive.
  - **describe:** `describe("ex:DBServer01")`:
    - outgoing includes `ex:impactsBusinessUnit ex:FinanceBU` with `inferred: true`;
    - incoming includes `ex:FIN_DB ex:hostedOn` with `inferred: false`.
  - **query:**
    - a SELECT returns compact names;
    - `inferred=False` hides `impactsBusinessUnit`;
    - an ASK returns `{boolean}`;
    - 250 generated rows give 200 rows and `truncated: true`.
  - **query rejections (Review Focus 2):** `INSERT DATA {...}`, `DELETE WHERE {...}`, a query containing `SERVICE <http://…>`, and a query of 6,000 characters each raise `ValueError`.
  - **resolve (Review Focus 3):**
    - the label `"Finance"`, in any case, resolves to `ex:FinanceBU`;
    - a label shared by two entities raises an error listing both.
  - **explain:**
    - `explain("ex:DBServer01", "ex:impactsBusinessUnit", "ex:FinanceBU")` gives `holds: true` and `inferred: true`;
    - its path is `FIN_DB hostedOn DBServer01` (reversed), then `FIN_DB supportsApplication OracleERP`, then `OracleERP ownedByBusinessUnit FinanceBU`;
    - its axioms mention the inverse, the sub-property, the transitive property and the property chain.
  - **explain plain answers (Review Focus 4):** a fact stated in the file gives `inferred: false` and a one-step path, and a false fact gives `holds: false`.
  - **validate:**
    - the enterprise file conforms with `shapes: 3`;
    - a copy with the `hostedOn` line removed reports one violation, focused on `ex:FIN_DB`;
    - **(Review Focus 5)** a file with no shapes gives `shapes: 0` and `conforms: None`.

- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_ontology_tools.py -q`.
  Expected: FAIL.

- [ ] **Step 3: Implement.**
  - **Query parsing:** use `rdflib.plugins.sparql.prepareQuery` for SELECT and ASK. If `prepareQuery` raises, or the parsed query isn't SELECT or ASK, reject it. Reject `SERVICE` with a word-boundary regex before parsing.
  - **Query timeout:** run the query in a worker thread with a 10 s wait. On timeout, raise "the query took too long", and leave the thread to finish.
  - **`explain`:** breadth-first over `stated` triples whose predicate is a defined object property, taking both directions. Collect axioms from the `inferred` graph for each predicate on the path, plus the target property: `owl:inverseOf`, `rdfs:subPropertyOf` up to the target, `owl:TransitiveProperty`, `owl:propertyChainAxiom`. State each axiom as a plain sentence.
  - **`validate`:** count `sh:NodeShape` subjects. If there are none, return `conforms: None`. Otherwise call `pyshacl.validate(stated, shacl_graph=stated, inference="rdfs")`.

- [ ] **Step 4: Run** the same command.
  Expected: PASS.

- [ ] **Step 5: Commit** with the message "Ontology store: schema, find, describe, query, explain, validate".

---

### Task 3: The `ontology` MCP server, a shared client, and the model tools

**Files:**
- Create: `src/agentic_solutions/common/mcp_client.py`: `InProcessMcpClient(server, *, unavailable: str, timeout_s=30)`, `UnavailableClient(message)` and `parse_result(CallToolResult)`. These are generalised from `rag_agent/library.py`.
- Modify: `src/agentic_solutions/agents/rag_agent/library.py`: `InProcessLibraryClient = …` subclasses or wraps the shared client, keeping its public names, so RAG's behaviour and tests are unchanged.
- Create: `src/agentic_solutions/mcp_servers/ontology/server.py` (`build_server(store) -> FastMCP`, with a plain-error subclass like `LibraryServer`), `config.py` (`OntologySettings`, `open_store(settings) -> OntologyStore`) and `__main__.py` (HTTP or `--stdio`, `ONTOLOGY_HOST`/`ONTOLOGY_PORT`, default `127.0.0.1:8767`).
- Create: `src/agentic_solutions/agents/knowledge_graph_agent/ontology.py`: `ontology_tools(client) -> list[BaseTool]` for the six tools, with generic descriptions.
- Test: `tests/test_ontology_server.py` and `tests/test_ontology_generic.py`

**Interfaces:**
- Consumes: `OntologyStore` from Tasks 1 and 2.
- Produces:
  - MCP tools named `describe_schema`, `find_entities`, `describe_entity`, `query`, `explain` and `validate`, with the argument names from spec §6;
  - every result includes `ontology_status` when `status["error"]` is set;
  - **refreshing:** `store.refresh()` is called at the start of each tool;
  - **when the store is unavailable:** every tool returns a tool error, "The ontology is unavailable: <reason>".

- [ ] **Step 1: Write the failing tests:**
  - **Server (`tests/test_ontology_server.py`),** run through `InProcessMcpClient` on the enterprise file:
    - each tool returns the Task 2 shape;
    - the tools are read-only;
    - errors are plain (no "Error executing tool");
    - editing a `tmp_path` copy between calls changes the next result.
  - **RAG unchanged:** the existing RAG library tests still pass.
  - **Genericity (`tests/test_ontology_generic.py`):**
    - every `.py` file under `mcp_servers/ontology/`, plus `knowledge_graph_agent/ontology.py`, contains none of `"ex:"`, `"example.com/enterprise"`, `"BusinessUnit"`, `"impactsBusinessUnit"`, `"hostedOn"`, `"dependsOn"`, `"DBServer01"` or `"FIN_DB"`. These are terms only the shipped ontology uses; ordinary words such as "supports" or "server" are allowed;
    - the six tools all run against `tests/fixtures/family.ttl`.

- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_ontology_server.py tests/test_ontology_generic.py tests/test_library_server.py -q`.
  Expected: the new tests FAIL.

- [ ] **Step 3: Implement.** Run the store's methods in `anyio.to_thread.run_sync`, and turn a `ValueError` into a `ToolError`.

- [ ] **Step 4: Run** the same command.
  Expected: PASS.

- [ ] **Step 5: Commit** with the message "Ontology MCP server with six generic read-only tools; shared in-process MCP client".

---

### Task 4: The Knowledge Graph agent

**Files:**
- Modify: `src/agentic_solutions/agents/knowledge_graph_agent/graph.py`, replacing the skeleton
- Modify: `tests/test_skeletons.py`, dropping `knowledge_graph_agent`
- Test: `tests/test_knowledge_graph_graph.py`

**Interfaces:**
- Produces:
  - `MAX_TOOL_ROUNDS = 8` and `SCHEMA_TOOL = "describe_schema"`;
  - `SYSTEM_PROMPT`, the spec §7 bullets;
  - `EDGE_LABELS`:
    - `ask` → `__end__` "stop"; `ask` → `ask` "empty"; `ask` → `agent` "question";
    - `agent` → `tools` "discover / query"; `agent` → `ask` "answer";
  - `LAYOUT`, for every node;
  - `build_graph(*, ontology, checkpointer=None, llm_factory=None)`;
  - `State`, with `messages` and `tool_rounds`.

- [ ] **Step 1: Write the failing tests,** with a recording model and a fake client, in the style of `tests/test_rag_graph.py`:
  - `test_first_question_forces_describe_schema`: on the first question, round 0 is bound with `tool_choice="describe_schema"`. On the second question in the same thread, round 0 has no forced choice.
  - `test_model_ignoring_forced_schema_still_reads_it`.
  - `test_round_cap`: after 8 rounds the call is bound with `{"type": "none"}`.
  - `test_stop_and_empty_routing`.
  - `test_edge_labels_cover_conditional_edges`.
  - `test_layout_places_every_node`.

- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_knowledge_graph_graph.py tests/test_skeletons.py -q`.
  Expected: FAIL.

- [ ] **Step 3: Implement** as RAG's agent does, minus the grader. The forced choice applies when `rounds == 0` and no earlier `ToolMessage` in the thread has `name == "describe_schema"`. The fallback inserts `describe_schema` with an id `schema-<uuid12>`.

- [ ] **Step 4: Run** the same command.
  Expected: PASS.

- [ ] **Step 5: Commit** with the message "Knowledge Graph agent: ReAct over the ontology tools, schema read first".

---

### Task 5: The Studio: registry, catalog, app, offline script and Guide

**Files:**
- Modify: `web/registry.py`: `BuildContext.ontology`, `_build_knowledge_graph`, and the `knowledge_graph` spec, with the spec §8 title, the spec §7 samples, `EDGE_LABELS` and `LAYOUT`.
- Modify: `web/config.py`: `ontology_file: str | None`, from `ONTOLOGY_FILE`.
- Modify: `web/app.py`: `_open_ontology_store(settings, stack)` (the seam) and `_open_ontology(settings, stack, app)`. On failure it falls back to `UnavailableClient`, as `_open_library` does. Wire it into `lifespan` and `build_context`.
- Modify: `web/catalog.yaml`: `memory/knowledge-graph` gains `demo: knowledge_graph`, and its `builds_on` becomes `[memory/session, cognitive/react, execution/tool-use]`.
- Modify: `web/offline/scripts.py`: the `KNOWLEDGE_GRAPH` script and `KNOWLEDGE_GRAPH_SAMPLES`.
- Modify: `agents/knowledge_graph_agent/explanation.md`: rewrite the Studio section as in spec §8, and review the generic sections against the writing guidelines.
- Modify tests:
  - `tests/fakes.py`: add `NoOntology`;
  - `test_registry.py`: expected edges, order, titles;
  - `test_catalog_api.py`: `LIVE_ROUTES` gains `memory/knowledge-graph`, and the guide count drops by one;
  - `test_catalog.py`, `test_edge_labels.py` (fixed layouts gain `knowledge_graph`), `test_guides.py` (node_topology ctx), `test_offline_scripts.py` (tool-bound), and every `BuildContext` construction (pass `ontology=NoOntology()`).
- Test: `tests/test_knowledge_graph_offline.py`

- [ ] **Step 1: Write the failing offline tests.** Use the real enterprise file through `InProcessMcpClient`.
  - `test_impact_sample`: "Which business units are affected if DBServer01 fails?" calls `describe_schema`, then `find_entities`, then `query`, then `explain`. The answer names Finance, and its "Facts:" list has `ex:DBServer01 ex:impactsBusinessUnit ex:FinanceBU (inferred)`.
  - `test_dependents_sample`: "What depends on the Finance database?" lists `ex:AP_INVOICES` and `ex:OracleERP` among the facts.
  - `test_not_modelled_sample`: "What business process is impacted by a change to the AP invoices table?" answers that the ontology doesn't model business processes, and has no "Facts:" list.
  - `test_every_fact_comes_from_a_tool_result`: for each sample, every "Facts:" line's subject and object appear in that run's tool results.

  Update the existing tests listed under Files.

- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_knowledge_graph_offline.py -q`.
  Expected: FAIL.

- [ ] **Step 3: Implement** the wiring and the script.
  - **Steps:** the script is tool-bound and works out its next step from this turn's tool results, like `_rag_step`. Its SPARQL text is fixed per sample.
  - **Not-modelled sample:** after `describe_schema`, it checks that no class or property label contains "process", then answers that the ontology doesn't model business processes. It names the closest things the ontology does model: business units and enterprise applications.

- [ ] **Step 4: Run** `.venv/bin/python -m pytest -q`.
  Expected: all pass.

- [ ] **Step 5: Commit** with the message "Studio: Knowledge Graph is a live demo over the ontology MCP server".

---

### Task 6: Live and browser checks

- [ ] **Step 1: Live check** with a scratch script (run with `python -I`), on Claude Haiku and DeepSeek. Use the three samples plus "Why is Finance affected by DBServer01?". Record:
  - that both models accept `tool_choice="describe_schema"`;
  - the tool sequence;
  - whether every fact in each answer is in `store.inferred` (checked by the script).

  Ledger any model that guesses outside the tools.

- [ ] **Step 2: Browser at 1440 × 900.** Run all three samples offline. Check that:
  - the Knowledge Graph card is live;
  - the fixed layout and labels are readable after a run;
  - the use-case section is hidden (none is set yet);
  - there are no console errors.

  Adjust `LAYOUT` if needed, and save `images/knowledge-graph-*.png`.

- [ ] **Step 3: Edit-while-running check.** Start the app with `ONTOLOGY_FILE` pointing at a scratch copy, ask about Finance, add a second business unit to the copy, and ask again. The new unit should appear without a restart.

- [ ] **Step 4: Run** `.venv/bin/python -m pytest -q`.
  Expected: all pass.

- [ ] **Step 5: Commit** any `LAYOUT` change, with the message "Knowledge Graph: layout and live checks".

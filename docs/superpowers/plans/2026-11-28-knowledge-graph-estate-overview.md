# Knowledge Graph Ontology Overview Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A "View the ontology" button on the Knowledge Graph page opens a dialog with a layered, column-per-class graph of every entity and stated relation in the loaded ontology.

**Architecture:**
- **Server:** a generic builder (`mcp_servers/ontology/overview.py`) turns an `OntologyStore` into a payload of classes with columns, nodes with rows, and edges.
- **Endpoint:** `GET /api/patterns/{id}/overview` refreshes the store and returns the payload, for patterns whose registry spec sets `overview=True`.
- **Frontend:** a new `static/overview.js` turns columns and rows into preset positions, and draws them with Cytoscape in a native `<dialog>`.

**Tech Stack:** Python 3.14, rdflib, FastAPI, pytest; ES modules, Cytoscape 3.30.2, Node tests in `tests/js`.

**Spec:** `docs/superpowers/specs/2026-11-28-knowledge-graph-estate-overview-design.md`

## Global Constraints

- **Generic:** no ontology-specific class or property names in code. Classes come from `store.defined_classes()`, relations from `store.defined_properties()`.
- **Stated triples only;** inferred ones are never drawn.
- **Limit:** 400 entities; above it, `too_large: true` and no nodes.
- **Copy:** button "View the ontology"; dialog title "What the ontology holds"; notes are one line, following the README's Writing Guidelines.
- **No `innerHTML`** outside `guide.js`: `test_innerhtml_only_in_guide_and_sanitized` must keep passing. Build the legend with `createElement` / `createElementNS`.
- **Desktop only,** checked at 1440 × 900.
- **Commits** use `git -c user.name=jairajchetty -c user.email=72214094+jairajchetty@users.noreply.github.com commit`, and messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **Class graph with cycles and self-loops** (in the family fixture, `parentOf` runs Woman → Man and Man → Woman): column ordering terminates, and every class gets a distinct column. Tested in Task 1.
2. **An ontology with classes but no individuals, or no relations:** an empty payload, not an error. The dialog says "The ontology has no entities to draw." Tested in Tasks 1 and 3.
3. **The ontology file missing or broken when the dialog opens:** the endpoint returns 200 with `error` set (the last good graph is kept on a parse error), never a 500. Tested in Task 2.
4. **Closing the dialog before the fetch returns, or opening it twice:** a late response is ignored, and the old graph is destroyed before a new one is drawn. Tested in Task 3 (the pure `OverviewSession` guard).
5. **An entity without `rdfs:label`, or typed with two defined classes:** it's labelled by `compact()` and placed once, in the first class by sorted IRI. Tested in Task 1.

---

### Task 1: Overview builder

**Files:**
- Create: `src/agentic_solutions/mcp_servers/ontology/overview.py`
- Test: `tests/test_ontology_overview.py`

**Interfaces:**
- Produces:
  - `MAX_ENTITIES = 400`
  - `build_overview(store: OntologyStore, limit: int = MAX_ENTITIES) -> dict`, which returns:
    ```
    {"classes": [{"id": str, "label": str, "count": int, "column": int}],   # sorted by column
     "nodes":   [{"id": str, "label": str, "cls": str, "row": int}],        # row within its column, from 0
     "edges":   [{"source": str, "target": str, "label": str}],
     "too_large": bool, "entities": int, "error": str | None}
    ```
  - Ids are `store.compact(term)`.
  - Class labels are `store.label(c) or compact`, and so are node labels.
  - Edge labels are the compact predicate's local name, the part after `:`.
  - `error` is `store.status["error"]`; the payload is still built from the last good graph.
  - When `too_large` is true, `classes` keeps its counts and columns, but `nodes` and `edges` are empty.

**Algorithm** (the tests don't fully determine it):
- **Entities:** `{s for s, _, c in stated.triples((None, RDF.type, None)) if c in defined_classes}`. Each goes in its first class, sorted by IRI.
- **Columns:** build the class graph from the stated edges (class of source → class of target), ignoring self-loops. Then compute depth = the longest path to a sink, with a DFS that treats an edge back to a node on the stack as absent (this breaks cycles). Sort the classes by (−depth, IRI), so the deepest source is on the left, and number the columns 0..n−1 in that order.
- **Rows:** start each column sorted by label. Then make three sweeps, left to right and then right to left. Each sweep re-sorts a column by the mean row of its neighbours in all other columns, keeping the current row when an entity has no neighbours, with ties broken by label.

- [ ] **Step 1: Write the failing tests,** using `OntologyStore` on `tests/fixtures/family.ttl` and on the shipped `enterprise.ttl`:
  - `test_family_overview_entities_and_edges`: `entities` equals the number of individuals with a defined class. Every edge's source and target are node ids, and every edge label is a `defined_properties()` local name. No edge is an inferred-only triple (for example, there's no `ancestorOf` edge unless it is stated).
  - `test_cycles_and_self_loops_terminate` (Review Focus 1): on the family fixture, the columns are a permutation of `range(len(classes))`.
  - `test_unlabelled_and_doubly_typed_entity(tmp_path)` (Review Focus 5): copy the family fixture and add `fam:Zed a fam:Man, fam:Person .` with no label. Zed appears once, with `label == "fam:Zed"`, in the class with the smaller IRI.
  - `test_empty_ontology(tmp_path)` (Review Focus 2): a file with one `owl:Class` and no individuals gives `nodes == []`, `edges == []` and `too_large is False`.
  - `test_limit`: `build_overview(store, limit=3)` on the family fixture gives `too_large is True`, `nodes == []`, and class counts still present.
  - `test_enterprise_overview`: 130 entities, 194 edges, 6 classes in 6 distinct columns. The class labelled "Table" (by `store.label`) has column 0. Each column's rows are `0..count−1`.
  - `test_no_ontology_names_in_code`: `overview.py`'s source contains none of `enterprise`, `fam:`, `ex:`, `Table` or `Server`.


- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_ontology_overview.py -q`.
  Expected: FAIL (ModuleNotFoundError).

- [ ] **Step 3: Implement** `build_overview` as described above.

- [ ] **Step 4: Run** `.venv/bin/python -m pytest tests/test_ontology_overview.py tests/test_ontology_generic.py -q`.
  Expected: PASS.

- [ ] **Step 5: Commit** with the message "Ontology overview: entities, stated relations and a layered layout".

---

### Task 2: Registry flag and endpoint

**Files:**
- Modify: `src/agentic_solutions/web/registry.py`: `PatternSpec.overview: bool = False`, an `overview` keyword in `_spec`, and `overview=True` for `knowledge_graph`.
- Modify: `src/agentic_solutions/web/app.py`: `pattern_detail` adds `"overview": spec.overview`; the new route `GET /api/patterns/{pattern_id}/overview`.
- Test: `tests/test_overview_api.py`

**Interfaces:**
- Consumes: `build_overview(store) -> dict` (Task 1) and `app.state.ontology_store`, which is never set when the store failed to open: read it with `getattr(request.app.state, "ontology_store", None)`.
- Produces:
  - `GET /api/patterns/{pattern_id}/overview` returns the Task 1 payload.
  - It returns 404 for an unknown pattern or one with `overview=False`.
  - When `app.state.ontology_store` is `None`, it returns 200 with `{"classes": [], "nodes": [], "edges": [], "too_large": False, "entities": 0, "error": "The ontology is not available."}`.
  - It calls `store.refresh()` in a threadpool (`run_in_threadpool`) before building.
  - It sends `Cache-Control: no-store`.

- [ ] **Step 1: Write the failing tests,** using the `client` fixture:
  - `test_detail_flags_overview`: `/api/patterns/knowledge_graph` has `overview is True`; `/api/patterns/rag` has `overview is False`.
  - `test_overview_payload`: the KG overview returns 200, with `entities == 130` and the `no-store` header.
  - `test_overview_404_for_other_patterns`: `/api/patterns/rag/overview` and `/api/patterns/nope/overview` return 404.
  - `test_overview_reports_broken_file(tmp_path)` (Review Focus 3):
    1. Build an app whose ontology store points at a copy of the family fixture, by monkeypatching `_open_ontology_store` to return `OntologyStore(copy)`.
    2. Fetch once, then append `"fam:Broken a ;; ."` to the copy and fetch again.
    3. Expect 200, an `error` containing "parse", and nodes still present.
  - `test_overview_when_store_unavailable`: monkeypatch `_open_ontology_store` to raise. Expect 200 with `error == "The ontology is not available."`.

- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_overview_api.py -q`.
  Expected: FAIL.

- [ ] **Step 3: Implement** the flag, the detail field and the route.

- [ ] **Step 4: Run** `.venv/bin/python -m pytest tests/test_overview_api.py tests/test_registry.py tests/test_api.py -q`.
  Expected: PASS.

- [ ] **Step 5: Commit** with the message "Studio: ontology overview endpoint for the Knowledge Graph pattern".

---

### Task 3: Button, dialog and drawing

**Files:**
- Create: `src/agentic_solutions/web/static/overview.js`
- Modify: `src/agentic_solutions/web/static/index.html`:
  - after `#use-case`: `<p class="overview-open" id="overview-open-row" hidden><button type="button" class="btn" id="overview-open">View the ontology</button></p>`;
  - at the end of `<body>`: `<dialog class="overview" id="overview" aria-labelledby="overview-title">`, containing a header with `<h2 id="overview-title">What the ontology holds</h2>` and a Close button `#overview-close`, then `#overview-note` (the status line), `#overview-graph` and `#overview-legend`.
- Modify: `src/agentic_solutions/web/static/app.js`: when the pattern detail has `overview`, unhide `#overview-open-row` and wire `openOverview(patternId)`; otherwise keep it hidden.
- Modify: `src/agentic_solutions/web/static/styles.css`:
  - `.overview` at `width: 92vw; height: 88vh`, with the navy surface `#0f2b46` and a backdrop;
  - `#overview-graph` with `flex: 1`;
  - legend styles.
- Test: `tests/js/overview.test.mjs`

**Interfaces:**
- Consumes: the Task 2 endpoint and the detail field `overview`.
- Produces, as pure exports in `overview.js` (tested in Node):
  - `PALETTE = ["#338ced","#e76624","#00a888","#d28e05","#e24d8b","#9887ef"]` and `SHAPES = ["ellipse","round-rectangle","rectangle","barrel","diamond","hexagon"]`, indexed by class column. Columns beyond 6 reuse the last colour with a new shape; the spec allows 6 hues.
  - `positions(payload, {width, height}) -> Map<id, {x, y}>`:
    - x = `column / max(1, columns − 1) * width`;
    - y = `row * height / max(1, tallestColumn − 1)`, with shorter columns centred vertically.
  - `overviewNote(payload) -> string | null`:
    - the error: `"The ontology could not be read: <error>"`, unless nodes exist, in which case `"Showing the last version that loaded. <error>"`;
    - too large: `"The ontology has <n> entities, too many to draw (the limit is 400)."`;
    - empty: `"The ontology has no entities to draw."`;
    - otherwise `null`.
  - `class OverviewSession { begin() -> token; isCurrent(token) -> bool; end() }`, which guards against late fetches (Review Focus 4).
  - Not pure: `openOverview(patternId)` shows the dialog, sets the note to "Loading…", then fetches. It ignores the response if the token isn't current, destroys any previous Cytoscape instance, then draws (after `document.fonts.load` for Public Sans):
    - preset layout from `positions` with `width = 220 * (columns - 1)` and `height = 15 * tallestColumn`, then `cy.fit(30)`;
    - node style: `data(colour)`, `data(shape)`, label `data(label)`, Public Sans 12, colour `#f3f6f8`, label on the right;
    - edge style: `#9cc7e8` at opacity 0.35;
    - hover fades everything outside `closedNeighborhood()`.

    On close (the `close` event: Esc, the Close button, or a backdrop click handled as a click on the dialog element itself), it calls `session.end()` and `cy.destroy()`, and returns focus to `#overview-open`.

- [ ] **Step 1: Write the failing Node tests** in `tests/js/overview.test.mjs`:
  - `positions`: a payload with columns 0..2 and column sizes 3, 1 and 2. Column 0 is at x 0 and column 2 at x `width`. The single node in column 1 sits at the vertical centre.
  - `overviewNote`: all five branches, with the exact strings above.
  - `OverviewSession` (Review Focus 4): a token from `begin()` is not current after `end()`, or after a second `begin()`.
  - Empty payload (Review Focus 2): `positions` returns an empty Map, and `overviewNote` returns the empty-ontology line.

- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_js.py -q`.
  Expected: FAIL (the module is missing).

- [ ] **Step 3: Implement** `overview.js`, the markup, the styles and the wiring in `app.js`.

- [ ] **Step 4: Run** `.venv/bin/python -m pytest tests/test_js.py tests/test_static.py -q`.
  Expected: PASS, including `test_innerhtml_only_in_guide_and_sanitized` and `test_scripts_only_from_allowed_cdns_with_pinned_versions`.

- [ ] **Step 5: Commit** with the message "Knowledge Graph: View the ontology button and dialog".

---

### Task 4: Browser check

- [ ] **Step 1: Check in the browser at 1440 × 900.** Run the app offline, open the Knowledge Graph page and click "View the ontology". Check that:
  - the button sits below the use case;
  - the dialog fills about 92% × 88% of the screen;
  - the six columns, readable names and the legend with counts show;
  - hovering an entity fades the rest;
  - Esc closes the dialog and focus returns to the button;
  - reopening redraws once;
  - the RAG page has no button;
  - there are no console errors.

  Save `images/knowledge-graph-ontology-overview.png`.

- [ ] **Step 2: Run** `.venv/bin/python -m pytest -q`.
  Expected: all pass.

- [ ] **Step 3: Commit,** if anything changed, with the message "Knowledge Graph: browser check of the ontology overview".

# Use Case Diagrams Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let `catalog.yaml` place SVG diagrams inside a pattern's use case text with a `[diagram N]` tag, and ship the Knowledge Graph architecture diagram.

**Architecture:** The catalog gains `use_case_diagrams` (a list of SVG file names in `web/static/diagrams/`), checked at startup with the tags. The pattern API passes the list. The frontend splits the use case into text and diagram blocks, and fetches each SVG and inserts it inline.

**Tech Stack:** Python and PyYAML (catalog), FastAPI (API), ES modules and `node:test` (frontend), hand-written SVG.

**Spec:** `docs/superpowers/specs/2026-12-02-use-case-diagrams-design.md`

## Global Constraints

- The tag is `[diagram N]`, alone as a paragraph. It is case-insensitive and allows extra spaces. A tag inside a sentence stays as text.
- Diagrams are numbered from 1, in list order.
- The files are in `src/agentic_solutions/web/static/diagrams/`, and each is a plain `.svg` name with no folders.
- An invalid catalog raises `CatalogError` naming the pattern's route.
- A listed diagram with no tag is shown after the last paragraph.
- Desktop only, 1440 px. Public Sans and the page's existing colours.

## Review Focus

1. **`[diagram 2]` with only one diagram listed:** startup fails, naming the route (Task 1 test).
2. **`../app.py` or `x.png` as a diagram name:** startup fails (Task 1 test).
3. **`see [diagram 1] below` mid-sentence:** stays as text (Task 2 test).
4. **A diagram listed but not tagged:** shown at the end (Task 2 test).
5. **An SVG fetch fails, or the user navigates away mid-fetch:** a note shows, or the result is dropped harmlessly. This is checked in the browser in Task 3, because the fetch is DOM code.

---

### Task 1: Catalog key, startup checks, API field

**Files:**
- Modify: `src/agentic_solutions/web/catalog.py`, `src/agentic_solutions/web/app.py:389`
- Test: `tests/test_catalog.py`, `tests/test_catalog_api.py`

**Interfaces:**
- Produces:
  - `CatalogPattern.use_case_diagrams: tuple[str, ...] = ()`;
  - `catalog.DIAGRAMS_DIR` (`Path(__file__).with_name("static") / "diagrams"`);
  - `load_catalog(path, diagrams_dir=DIAGRAMS_DIR)`;
  - `catalog.DIAGRAM_TAG`, a compiled regex `^\[\s*diagram\s+(\d+)\s*\]$` with re.I, matched against a stripped paragraph;
  - the page JSON key `"use_case_diagrams": list[str]`, taken from the target pattern, like `use_case`.

- [ ] **Step 1: Write the failing tests in `tests/test_catalog.py`.** Use `MINI` plus a `use_case` with a `[diagram 1]` paragraph, and `tmp_path/"diagrams"` holding `a.svg`. Pass `diagrams_dir` in each case:
  - `test_use_case_diagrams_load_in_order`: the list `[a.svg]` loads as `("a.svg",)`, and a pattern without the key gets `()`.
  - `test_diagram_tag_without_a_listed_diagram_fails`: `[diagram 2]` with one listed fails, matching `gov/ok.*diagram 2`.
  - `test_missing_diagram_file_fails`: `b.svg` is listed but absent, and the error matches `b.svg`.
  - `test_diagram_name_must_be_a_plain_svg_name`: `../a.svg`, `sub/a.svg` and `a.png` each fail, matching `use_case_diagrams`.
  - `test_diagrams_without_use_case_fail`: this matches `use_case`.
  - `test_mid_sentence_tag_is_not_checked`: the text `see [diagram 3] here` with no diagrams loads.
  - `test_shipped_catalog_diagrams_exist`: every listed file in the real `CATALOG` exists in `c.DIAGRAMS_DIR`.

  In `tests/test_catalog_api.py`, `test_page_carries_use_case_diagrams` checks that the knowledge-graph page's `use_case_diagrams` equals the catalog entry's list.
- [ ] **Step 2: Run the tests.** `pytest tests/test_catalog.py tests/test_catalog_api.py -q`. Expected: the new tests FAIL (unknown key, or a missing attribute).
- [ ] **Step 3: Implement.**
  - Add the key to `PATTERN_KEYS`.
  - Read it with `strings()`.
  - Check names with `re.fullmatch(r"[A-Za-z0-9._-]+\.svg", name)` and not starting with `.`.
  - Check that the files exist.
  - Check tags by splitting `use_case` on `\n\s*\n`.
  - Add the API field.
- [ ] **Step 4: Run the tests.** Run the same command as Step 2. Expected: PASS.
- [ ] **Step 5: Commit.** "Catalog: use_case_diagrams and the [diagram N] tag".

### Task 2: Frontend blocks and rendering

**Files:**
- Modify: `src/agentic_solutions/web/static/guide.js`, `src/agentic_solutions/web/static/app.js:197`, `src/agentic_solutions/web/static/styles.css` (after `.use-case-text`)
- Test: `tests/js/guide.test.mjs`

**Interfaces:**
- Consumes: the page JSON `use_case_diagrams`.
- Produces: `useCaseBlocks(text, diagrams) -> Array<{text: string} | {diagram: string}>`, in `guide.js`. The `diagram` value is the file name.

- [ ] **Step 1: Write the failing test.** `useCaseBlocks places diagrams where their tags stand`:
  - `useCaseBlocks("One.\n\n[diagram 1]\n\nTwo.", ["a.svg"])` returns `[{text:"One."},{diagram:"a.svg"},{text:"Two."}]`.
  - `"[ Diagram 1 ]"` becomes the diagram.
  - `"see [diagram 1] here"` stays text, and the then-unplaced `a.svg` is appended at the end.
  - Diagrams 1 and 2 with only `[diagram 2]` tagged put `b.svg` in place and `a.svg` at the end.
  - `useCaseBlocks(null, undefined)` returns `[]`.
- [ ] **Step 2: Run the test.** `node --test tests/js/guide.test.mjs`. Expected: FAIL (`useCaseBlocks` is not exported).
- [ ] **Step 3: Implement `useCaseBlocks`** on top of `useCaseParagraphs`. In `renderPageChrome`, render `{text}` as `<p>` as now, and `{diagram}` as `<figure class="use-case-diagram">`. That figure is filled by fetching `/static/diagrams/<name>`, parsing it with `DOMParser` (`image/svg+xml`), and appending the `<svg>` element.
  - If the response is not ok or fails to parse, the figure shows the text "This diagram could not be loaded."
  - If the figure is no longer in the document when the fetch lands, the result is dropped.
  - CSS: `.use-case-diagram { margin: 1.25em 0; } .use-case-diagram svg { display: block; width: 100%; height: auto; }`
- [ ] **Step 4: Run the tests.** `node --test tests/js/*.test.mjs`. Expected: PASS.
- [ ] **Step 5: Commit.** "Use case: place diagrams where [diagram N] stands".

### Task 3: The Knowledge Graph architecture diagram

**Files:**
- Create: `src/agentic_solutions/web/static/diagrams/knowledge-graph-architecture.svg`
- Modify: `src/agentic_solutions/web/catalog.yaml` (add the `[diagram 1]` paragraph after the last knowledge-graph paragraph, plus `use_case_diagrams: [knowledge-graph-architecture.svg]`; and add the key to the header comment)

- [ ] **Step 1: Draw the SVG.**
  - A `viewBox` about 1100 wide, with `role="img"`, a `<title>` and a `<desc>`.
  - Four boxes from left to right:
    - **Agent**, with the subtitle "LLM + loop";
    - **MCP server**, with a two-column table:
      - describe_schema: classes and properties;
      - find_entities: search names and labels;
      - describe_entity: every fact on one entity;
      - query: SPARQL, stated or inferred;
      - explain: why an inferred fact holds;
      - validate: SHACL check;
    - **Reasoner**, with the subtitle "OWL 2 RL (owlrl)";
    - **Ontology model**, with the subtitle "enterprise.ttl: classes, properties, individuals".
  - Arrows: "tool calls" and "results" between Agent and MCP server, "reads" from MCP server to Reasoner, and "reasons over" from Reasoner to Ontology model.
  - Text uses `font-family="Public Sans, sans-serif"`. Fills and strokes use the page's paper and ink colours from `styles.css`, and the tool names are monospace.
- [ ] **Step 2: Update the catalog.** Then run `pytest -q` and `node --test tests/js/*.test.mjs`. Expected: all pass, including `test_shipped_catalog_diagrams_exist`.
- [ ] **Step 3: Browser check.** Start the app on port 8010 and use Chrome at 1440 × 900 through CDP. Expected:
  - the diagram shows after the last paragraph, with readable text and nothing clipped;
  - there are no console errors;
  - the RAG page shows no figure;
  - renaming the file in a copy makes the page show the could-not-load note.
- [ ] **Step 4: Commit.** "Knowledge Graph: architecture diagram in the use case".

# Knowledge Graph: estate overview graph: design

Date: 2026-11-28
Status: draft for approval
Builds on: `2026-11-29-enterprise-ontology-example-data-design.md`

## 1. Intent

The Knowledge Graph page shows the agent and its trace, but not the data the agent reasons over. A visual overview of the whole estate, opened from a button below the title and the use case text, shows readers what is in the ontology before they ask a question.

**Owner's choice:** option A, layered columns by class (sample: `images/graph-samples/a-layered.html`).

## 2. Goals, non-goals, anti-goals

**Goals**
- **One overview of the whole estate:** every entity and every stated relation, with readable names.
- **Generic:** drawn from whatever ontology file is loaded. If the owner replaces the file, the graph follows after a page reload, with no code change.
- **Explorable:** hover an entity to highlight its connections, plus scroll to zoom and drag to pan. A legend gives each class's colour, shape and count.

**Non-goals**
- No link between the overview and the agent's run (for example, no highlighting of the entities an answer used).
- No editing of the ontology from the page.
- No inferred relations, because they would clutter the view (see §4).

**Anti-goals**
- **Ontology-specific code:** no class or property names in code.
- **A drawing that can't be read:** the dialog shows a note instead of the graph when the ontology is too large to draw.

## 3. Approaches considered

| Option | Trade-off |
|---|---|
| **A. Layered columns by class** (chosen) | All names readable; the left-to-right flow follows the impact questions. Tall and dense in the middle. |
| B. Force-directed network | Shows clusters, but names overlap until you zoom, and the layout changes on every load. |
| C. Class map with counts | Clear model structure, but doesn't show the actual estate. |

## 4. Design

**Data (server, Python):** a new function builds the overview from the `OntologyStore`:
- **Entities:** individuals with a stated `rdf:type` in `defined_classes()`. An individual with several defined classes goes in the first class by sorted name (the builder may choose a better rule).
- **Relations:** stated triples between two such entities whose predicate is in `defined_properties()`. Stated only: the inferred graph adds chains such as `impactsBusinessUnit`, which would double the lines; hovering an entity shows its direct links instead.
- **Columns:** one per class. Their order comes from the longest path over the class-to-class relation graph, so relations mostly point left to right; classes at the same depth get separate columns, ordered by name. Cycles are broken so the ordering always ends.
- **Rows:** a barycenter ordering within each column (three passes) to reduce crossings.
- **Payload:** `{classes: [{id, label, count, column}], nodes: [{id, label, cls}], edges: [{source, target, label}]}`. Labels use the store's own `label()` and `compact()`.
- **Limit:** 400 entities at most. Above that, the payload says it's too large, and the dialog shows a one-line note instead of the graph.

**Endpoint:** `GET /api/patterns/knowledge_graph/overview` returns the payload. It refreshes the store first, so an edited file shows the next time the dialog opens. If the ontology is unavailable, it returns the store's error and the dialog shows a one-line note.

**Page:** the graph is not embedded in the page. On the Knowledge Graph page only, a button labelled "View the ontology" sits below `#use-case` in the purpose sheet (owner's request). It opens the graph in a modal dialog, a native `<dialog>` shown with `showModal()`:
- **Size:** about 92% of the viewport's width and 88% of its height, with the title "What the ontology holds" and a Close button. Esc, the Close button, or a click on the backdrop closes it, and focus returns to the button.
- **Loading:** the payload is fetched each time the dialog opens, so an edited file shows without reloading the page. While it loads, the dialog shows "Loading…". If there's an error or the ontology is too large, the dialog shows a one-line note instead of the graph.
- **Graph:** a Cytoscape graph (already loaded) using preset positions from the payload's column and row, fitted to the dialog. Labels are in Public Sans, drawn after the web fonts load. The categorical palette is used in the sample's order, plus a shape per class, so colour is never the only cue.
- **Interaction:** hover highlights an entity's closed neighbourhood and fades the rest; scroll to zoom and drag to pan.
- **Legend:** below the graph, inside the dialog, with each class's count.
- **Cleanup:** the graph is destroyed when the dialog closes.

Desktop only (1440 px). Which patterns show an overview is set in the registry spec, not by testing the pattern id in the frontend.

## 5. Testing

- **Builder, family fixture:** entities, relations and columns are right, and no family-specific names appear in code.
- **Builder, shipped file:** 130 entities, 194 relations, 6 classes in 6 distinct columns, with Table first and Server or Business unit last.
- **Cycle:** a fixture whose class graph has a cycle still gets an ordering.
- **Limit:** an ontology over 400 entities returns the too-large flag.
- **Endpoint:** returns the payload, and the error when the store is unavailable.
- **Browser at 1440 × 900:** the button shows below the use case on the Knowledge Graph page only. The dialog opens with readable names, hover works, Esc closes it and returns focus, and there are no console errors.

## 6. Calls made in this design (for the owner to check)

- **Stated relations only** (inferred ones are left out).
- **The 400-entity limit** with a fallback note.
- **The button label "View the ontology" and the dialog title "What the ontology holds",** not "The estate": the ontology file can change completely, so the title stays generic.
- **Layout computed on the server,** so it can be tested in Python and is the same on every load.

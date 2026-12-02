# Use case diagrams: design

Date: 2026-12-02
Status: draft for approval

## Intent

The owner wants to place diagrams inside a pattern's use case text, where the text needs them. The first diagram is the Knowledge Graph architecture: Agent → MCP server (with a table of its six tools) → Reasoner → Ontology model.

## Approaches

| Option | Trade-off |
|---|---|
| **A. A hand-drawn SVG file, placed inline** (chosen) | Uses Public Sans and the page colours, and any pattern can have one. The tool table is edited by hand if the tools change. |
| B. The same SVG shown as an `<img>` | Less code, but the text falls back to a system font. |
| C. Built from the live MCP server's tool list | Always matches the server, but needs a new endpoint and is specific to one pattern. |

## Design

**Catalog (`catalog.yaml`):** a new optional pattern key, `use_case_diagrams`, lists SVG file names in order. They are numbered from 1:

```yaml
use_case: |
  …the agent first discovers the ontology using describe_schema…

  [diagram 1]
use_case_diagrams: [knowledge-graph-architecture.svg]
```

**The tag:** `[diagram N]` must be a paragraph of its own (blank lines before and after it). That paragraph is replaced by diagram N. The tag is case-insensitive and allows extra spaces, so `[Diagram 1]` works too. A tag inside a sentence stays as text.

**Checks at startup:** these follow the catalog's existing rule that an invalid file stops the app, with a message naming the pattern:
- a tag that names a diagram that isn't listed;
- a listed file that isn't in `static/diagrams/`;
- a name that isn't a plain `.svg` file name (no folders);
- `use_case_diagrams` without `use_case`.

A listed diagram that no tag places is shown after the last paragraph, so nothing silently goes missing.

**Files:** the SVGs live in `web/static/diagrams/` and are served by the existing static mount.

**Page:**
- The pattern API passes the list as `use_case_diagrams`.
- `useCaseParagraphs` returns text paragraphs and diagram markers in order.
- The page fetches each SVG and inserts it inline, in a `<figure class="use-case-diagram">`.
- Each SVG has a `<title>` and `role="img"` for screen readers.
- If a fetch fails, a one-line note says the diagram could not be loaded.
- The drawing is at most the text column's width and is drawn for 1440 px desktop (no phone layout).

**The first diagram:** four boxes from left to right on the paper style.
- **Agent:** the LLM and its loop.
- **MCP server:** a two-column table of the six tools (`describe_schema`, `find_entities`, `describe_entity`, `query`, `explain`, `validate`), each with one short line on what it does.
- **Reasoner:** OWL 2 RL (owlrl).
- **Ontology model:** `enterprise.ttl`, holding the classes, properties and individuals.

The arrows are labelled "tool calls" and "results", "reads" and "reasons over". It is placed after the paragraph that describes the implementation.

## Testing

- **Catalog:** parsing, each startup check, and that the shipped catalog is valid.
- **JS:** the paragraph splitter for a tag on its own, a tag inside a sentence, case and spaces, and an unplaced diagram.
- **Browser at 1440 × 900:** the diagram shows in place with readable text, and there are no console errors.

## Left to the builder

- The exact SVG styling, within the page's existing colours and fonts.
- The wording of the error messages.

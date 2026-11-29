// Unit tests for the ontology overview's pure helpers: positions, notes and the session guard.
import { test } from "node:test";
import assert from "node:assert/strict";
import { OverviewSession, closesOnClick, overviewNote, positions, sameColumnEdges } from "../../src/agentic_solutions/web/static/overview.js";

const cls = (id, column, count) => ({ id, label: id, count, column });
const node = (id, c, row) => ({ id, label: id, cls: c, row });
const PAYLOAD = {
  classes: [cls("a", 0, 3), cls("b", 1, 1), cls("c", 2, 2)],
  nodes: [node("a0", "a", 0), node("a1", "a", 1), node("a2", "a", 2), node("b0", "b", 0),
          node("c0", "c", 0), node("c1", "c", 1)],
  edges: [], too_large: false, entities: 6, error: null,
};
const EMPTY = { classes: [], nodes: [], edges: [], too_large: false, entities: 0, error: null };

test("positions puts columns across the width and spreads each column over the height", () => {
  const at = positions(PAYLOAD, { width: 600, height: 300 });
  assert.equal(at.get("a0").x, 0);
  assert.equal(at.get("b0").x, 300);
  assert.equal(at.get("c0").x, 600);
  assert.deepEqual(["a0", "a1", "a2"].map((id) => at.get(id).y), [50, 150, 250]);
  assert.equal(at.get("b0").y, 150);                        // one node, in the middle
  assert.deepEqual(["c0", "c1"].map((id) => at.get(id).y), [75, 225]);
});

test("positions of an empty ontology is empty", () => {    // Review Focus 2
  assert.equal(positions(EMPTY, { width: 600, height: 300 }).size, 0);
});

test("overviewNote covers every case", () => {
  assert.equal(overviewNote(PAYLOAD), null);
  assert.equal(overviewNote(EMPTY), "The ontology has no entities to draw.");
  assert.equal(overviewNote({ ...EMPTY, error: "Parse error at line 3" }),
               "The ontology could not be read: Parse error at line 3");
  assert.equal(overviewNote({ ...PAYLOAD, error: "Parse error at line 3" }),
               "Showing the last version that loaded. Parse error at line 3");
  assert.equal(overviewNote({ ...EMPTY, classes: PAYLOAD.classes, too_large: true, entities: 512 }),
               "The ontology has 512 entities, too many to draw (the limit is 400).");
});

test("a session token goes stale when the dialog closes or opens again", () => {  // Review Focus 4
  const session = new OverviewSession();
  const first = session.begin();
  assert.ok(session.isCurrent(first));
  const second = session.begin();
  assert.ok(!session.isCurrent(first));
  assert.ok(session.isCurrent(second));
  session.end();
  assert.ok(!session.isCurrent(second));
});

test("only a press and release both on the backdrop close the dialog", () => {   // review: drag out
  const dialog = {}, graph = {};
  assert.ok(closesOnClick(dialog, dialog, dialog));
  assert.ok(!closesOnClick(graph, dialog, dialog));   // a pan released past the edge
  assert.ok(!closesOnClick(dialog, graph, dialog));
});

test("links inside one column are marked so they curve around the entities between", () => {  // review
  const payload = { ...PAYLOAD, edges: [{ source: "a0", target: "a2", label: "p" },
                                        { source: "a0", target: "b0", label: "p" }] };
  assert.deepEqual([...sameColumnEdges(payload)], [0]);
});

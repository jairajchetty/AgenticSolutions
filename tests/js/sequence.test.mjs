// Unit tests for the sequence diagram's pure row builder.
import { test } from "node:test";
import assert from "node:assert/strict";
import { sequenceRows } from "../../src/agentic_solutions/web/static/sequence.js";

const ev = (label, turn, extra = {}) =>
  ({ type: "seq", from: "agent", to: "tools", label, kind: "call", detail: null, turn, ...extra });

test("rows number per turn and add a divider", () => {
  const rows = sequenceRows([ev("a", 1), ev("b", 1), ev("c", 2), ev("d", 2)]);
  assert.deepEqual(rows.map((r) => r.divider ? "---" : `${r.n}:${r.label}`),
                   ["1:a", "2:b", "---", "1:c", "2:d"]);
});

test("reported rows keep kind reported", () => {
  const rows = sequenceRows([ev("POST /verify", 1, { from: "seller", to: "facilitator", kind: "reported" })]);
  assert.equal(rows[0].kind, "reported");
  assert.equal(rows[0].from, "seller");
});

test("restore rebuilds rows and payments", () => {
  const saved = [ev("a", 1), ev("b", 2, { detail: "d" })];
  const live = saved.map(({ turn, ...rest }) => rest);  // streamed without a turn
  const liveRows = sequenceRows(live.map((e, i) => ({ ...e, turn: i + 1 })));
  assert.deepEqual(sequenceRows(saved), liveRows);
  assert.equal(sequenceRows(saved)[2].detail, "d");
});

test("an event with no turn belongs to the turn before it", () => {
  const rows = sequenceRows([ev("a", 2), { ...ev("b"), turn: undefined }]);
  assert.deepEqual(rows.map((r) => r.n), [1, 2]);
});

test("fit cuts long text with an ellipsis and keeps short text", async () => {
  const { fit } = await import("../../src/agentic_solutions/web/static/sequence.js");
  assert.equal(fit("short", 100, 6), "short");
  assert.equal(fit("a".repeat(40), 60, 6), `${"a".repeat(9)}…`);
});

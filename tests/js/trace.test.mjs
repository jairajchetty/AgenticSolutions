// Unit tests for the state view's pure helper: which strings are shown as a JSON tree.
import { test } from "node:test";
import assert from "node:assert/strict";
import { jsonInText } from "../../src/agentic_solutions/web/static/trace.js";

test("a string holding a JSON object or array is read as JSON", () => {
  assert.deepEqual(jsonInText('{"classes": [{"name": "ex:Table"}]}'), { classes: [{ name: "ex:Table" }] });
  assert.deepEqual(jsonInText('  [1, 2]\n'), [1, 2]);
});

test("anything else stays a string", () => {
  for (const s of ["plain text", "42", '"quoted"', "true", "null", "{not json", '{"cut": "abc…', ""]) {
    assert.equal(jsonInText(s), null, s);
  }
});

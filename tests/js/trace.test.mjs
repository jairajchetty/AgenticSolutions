// Unit tests for the state view's pure helper: JSON text shown pretty-printed.
import { test } from "node:test";
import assert from "node:assert/strict";
import { prettyJson } from "../../src/agentic_solutions/web/static/trace.js";

test("a string holding a JSON object or array is indented, one field per line", () => {
  assert.equal(prettyJson('{"classes":[{"name":"ex:Table"}]}'),
               '{\n  "classes": [\n    {\n      "name": "ex:Table"\n    }\n  ]\n}');
  assert.equal(prettyJson("  [1,2]\n"), "[\n  1,\n  2\n]");
});

test("anything else is left alone", () => {
  for (const s of ["plain text", "42", '"quoted"', "true", "null", "{not json", '{"cut": "abc…', ""]) {
    assert.equal(prettyJson(s), null, s);
  }
});

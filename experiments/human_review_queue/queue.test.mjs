import { readFileSync } from "node:fs";
import test from "node:test";
import assert from "node:assert/strict";
import { runInNewContext } from "node:vm";

const html = readFileSync(new URL("./index.html", import.meta.url), "utf8");
const logic = html.split("<script>")[1].split("// DOM application")[0];
const { demos, ordered, eligible, makeDraft } = runInNewContext(
  logic + "\n({ demos, ordered, eligible, makeDraft });",
);

test("four unique synthetic cases and critical priority first", () => {
  assert.equal(new Set(demos.map((demo) => demo.id)).size, 4);
  assert.equal(ordered(demos[0])[0].id, "replicas");
  assert.notEqual(demos[0].fields[0].id, ordered(demos[0])[0].id);
});

test("wrong-source and AI annotations cannot be chosen", () => {
  const row = demos[1].fields[0];
  assert.equal(eligible(row, row.annotations[0]), false);
  assert.equal(eligible(row, row.annotations[1]), false);
  assert.equal(eligible(row, row.annotations[2]), true);
  assert.equal(demos[2].fields[0].annotations.some((a) => eligible(demos[2].fields[0], a)), false);
});

test("unvisited stays unresolved and manual drafting is distinct", () => {
  const draft = makeDraft(demos[0], new Map([["replicas", {status:"manual_draft", value:"3 replicas", note:"Synthetic edit"}]]));
  assert.equal(draft.signed, false);
  assert.equal(draft.synthetic, true);
  assert.equal(draft.fields[0].status, "manual_draft");
  assert.equal(draft.fields[1].status, "unresolved");
  assert.equal(Object.hasOwn(draft, "approval"), false);
  assert.equal(Object.hasOwn(draft.fields[1], "value"), false);
});

import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import test from "node:test";
import assert from "node:assert/strict";
import { runInNewContext } from "node:vm";

const html = readFileSync(new URL("./index.html", import.meta.url), "utf8");
const logic = html.split('<script type="text/javascript">')[1].split("const $=id=>")[0];
const { corpus, digest, validatePreferencePair, preferenceDraft } = runInNewContext(
  logic + "\nreturn {corpus,digest,validatePreferencePair,preferenceDraft};})();",
);
const stable = (value) => JSON.stringify(value);
const first = corpus[0];

test("all six bundled comparisons match the frozen synthetic corpus digest", () => {
  assert.equal(new Set(corpus.map((pair) => pair.id)).size, 6);
  assert.equal(createHash("sha256").update(stable(corpus)).digest("hex"), digest);
  assert.ok(corpus.every(validatePreferencePair));
});

test("swapping presentation does not change any export bytes", () => {
  for (const pair of corpus) {
    const swapped = {...pair, candidates:[...pair.candidates].reverse()};
    for (const answer of [...pair.candidates.map((c) => c.id), "equivalent", "neither", "unsure"]) {
      assert.equal(stable(preferenceDraft(pair,answer,"direct_evidence")), stable(preferenceDraft(swapped,answer,"direct_evidence")));
    }
  }
});

test("reject unknown, tampered, duplicate, stale and out-of-scope evidence", () => {
  for (const corrupt of [
    (p) => p.candidates.pop(),
    (p) => { p.candidates[1] = p.candidates[0]; },
    (p) => { p.candidates[0].revision = "rev0"; },
    (p) => { p.candidates[0].scope = "env2"; },
    (p) => { p.candidates[0].id = "foreign"; },
    (p) => { p.candidates[0].text = "Changed"; },
    (p) => { p.question = "Unknown question"; },
  ]) {
    const invalid = structuredClone(first);
    corrupt(invalid);
    assert.equal(validatePreferencePair(invalid), false);
    assert.equal(preferenceDraft(invalid,first.candidates[0].id,"direct_evidence"), null);
  }
  assert.equal(preferenceDraft(first,null,"direct_evidence"), null);
  assert.equal(preferenceDraft(first,"unknown","direct_evidence"), null);
  assert.equal(preferenceDraft(first,first.candidates[0].id,""), null);
  assert.equal(preferenceDraft(first,first.candidates[0].id,"free text"), null);
});

test("export contains only canonical metadata and is not training eligible", () => {
  const draft = preferenceDraft(first,first.candidates[1].id,"direct_evidence");
  assert.deepEqual(Object.keys(draft).sort(), ["schema","corpus_sha256","synthetic_only","training_eligible","scope_id","revision_id","question_id","pair_id","candidate_ids","decision","reason","preferred_ref","rejected_ref"].sort());
  assert.equal(draft.schema,"target.preference-draft.v1");
  assert.equal(draft.training_eligible,false);
  assert.equal(draft.synthetic_only,true);
  assert.equal(draft.preferred_ref,first.candidates[1].id);
  assert.equal(draft.rejected_ref,first.candidates[0].id);
  assert.ok(!stable(draft).includes(first.question));
  assert.ok(first.candidates.every((candidate) => !stable(draft).includes(candidate.text)));
  for (const answer of ["equivalent","neither","unsure"]) {
    const unresolved = preferenceDraft(first,answer,"insufficient_context");
    assert.equal(unresolved.decision,answer);
    assert.equal(unresolved.preferred_ref,null);
    assert.equal(unresolved.rejected_ref,null);
  }
});

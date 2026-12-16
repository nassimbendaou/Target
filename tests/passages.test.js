import test from "node:test";
import assert from "node:assert/strict";
import { passageSource, passageStatus } from "../frontend/passages-view.js";

test("only typed sources in the current receipt or its linked run can navigate", () => {
  const id = "12345678-9abc-4def-abcd-123456789abc";
  assert.deepEqual(passageSource({ kind: "decision" }, null), {
    kind: "decision",
  });
  assert.deepEqual(
    passageSource({ kind: "run_event", job_id: id, event_id: 8 }, id),
    { kind: "run_event", jobId: id, eventId: 8 },
  );
  assert.equal(
    passageSource({ kind: "run_event", job_id: id, event_id: 8 }, null),
    null,
  );
  assert.equal(
    passageSource({ kind: "run_event", job_id: id, event_id: "8" }, id),
    null,
  );
  assert.equal(passageSource({ kind: "link", href: "/arbitrary" }, id), null);
});
test("no hits, available suggestions, and fallback are distinct", () => {
  assert.match(passageStatus("lexical", 0), /No relevant passage/);
  assert.match(passageStatus("reranked", 2), /2 suggested passages.*Verify/);
  assert.match(
    passageStatus("lexical_fallback", 1),
    /Ranking unavailable.*Keyword matches only/,
  );
});

test("ranking attribution is explicit and unknown modes never claim a model", () => {
  assert.match(
    passageStatus("reranked", 2),
    /^Model reordered keyword matches\./,
  );
  assert.match(passageStatus("lexical", 1), /^Keyword search\./);
  assert.match(passageStatus("lexical_fallback", 1), /^Ranking unavailable\./);
  assert.match(passageStatus("unexpected", 1), /^Ranking mode unavailable\./);
});

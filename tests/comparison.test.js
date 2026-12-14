import { test } from "node:test";
import assert from "node:assert/strict";
import {
  completedRuns,
  selectPair,
  compareFields,
  durationDelta,
  elapsed,
  formatTime,
  outputDifference,
} from "../frontend/comparison.js";

function run(id, status = "succeeded", templateId = "smoke") {
  return {
    id,
    status,
    return_code: 0,
    started_at: "2026-03-01T10:00:00.001000+00:00",
    finished_at: "2026-03-01T10:00:01.001000+00:00",
    template: {
      id: templateId,
      name: "Smoke",
      group: "Diagnostics",
      inventory: { id: "local", name: "Local" },
      target_group: "control",
      target_hosts: ["localhost"],
      revision: "a".repeat(64),
      source_hashes: {
        "playbook.yml": "b".repeat(64),
        "inventory.yml": "c".repeat(64),
        "ansible.cfg": "d".repeat(64),
      },
    },
  };
}

test("only terminal states can enter a comparison", () => {
  const statuses = [
    "queued",
    "running",
    "cancelling",
    "succeeded",
    "cancelled",
    "failed",
    "timed_out",
    "future-state",
  ];
  const jobs = statuses.map((status, i) => run(i, status));
  assert.deepEqual(completedRuns(jobs), jobs.slice(3, 7));
});

test("zero and one run never produce a self-comparison", () => {
  assert.deepEqual(selectPair([]), {});
  const only = run("one");
  assert.deepEqual(selectPair([only], "one", "one"), {
    baseline: undefined,
    candidate: only,
  });
});

test("prefer earlier successful runs of the same template, even after a failure", () => {
  const jobs = [
    run("newer"),
    run("selected", "timed_out"),
    run("other", "succeeded", "ping"),
    run("failed", "failed"),
    run("good"),
    run("old"),
  ];
  const pair = selectPair(jobs, null, "selected");
  assert.equal(pair.baseline.id, "good");
  assert.equal(pair.candidate.id, "selected");
  assert.equal(selectPair(jobs.slice(1, 4)).baseline.id, "failed");
  assert.equal(selectPair(jobs, "old", "selected").baseline.id, "old");
});

test("manual order, duplicate IDs and eviction use distinct valid records", () => {
  const jobs = [run("a"), run("b", "succeeded", "ping"), run("c")];
  assert.deepEqual(selectPair(jobs, "a", "b"), {
    baseline: jobs[0],
    candidate: jobs[1],
  });
  assert.deepEqual(selectPair(jobs, "b", "a"), {
    baseline: jobs[1],
    candidate: jobs[0],
  });
  assert.deepEqual(selectPair(jobs, "a", "a"), selectPair(jobs));
  assert.deepEqual(selectPair(jobs, "lost", "gone"), selectPair(jobs));
  assert.equal(selectPair(jobs, null, "c").baseline.id, "a");
});

test("equal prefixes do not hide changed hashes; labels and exit code use the persisted job", () => {
  const a = run("a");
  const b = run("b");
  b.template.name = "Renamed";
  b.template.source_hashes["playbook.yml"] = "b".repeat(63) + "e";
  b.return_code = 1;
  const evidence = compareFields(a, b);
  assert.deepEqual(
    evidence.filter((f) => f.state === "Changed").map((f) => f.label),
    ["Exit code", "Template", "Playbook"],
  );
  assert.equal(evidence.find((f) => f.label === "Exit code").left, 0);
});

test("missing snapshots and absent codes are unknown, even when absent on both sides", () => {
  const a = run("a");
  delete a.template.revision;
  delete a.template.source_hashes;
  a.return_code = null;
  for (const other of [run("b"), structuredClone(a)]) {
    const evidence = compareFields(a, other);
    assert.equal(evidence.filter((f) => f.state === "Unknown").length, 5);
    assert.equal(durationDelta(a, other), "Not comparable");
  }
});

test("duration is signed, in milliseconds, and reverses with the pair", () => {
  const a = run("a");
  const b = run("b");
  b.finished_at = "2026-03-01T10:00:01.077000+00:00";
  assert.equal(durationDelta(a, b), "+76 ms");
  assert.equal(durationDelta(b, a), "−76 ms");
  assert.equal(durationDelta(a, run("copy")), "Same duration");
  assert.equal(formatTime(elapsed(a)), "1.000 s");
});

test("startup recovery, missing, invalid and reversed timestamps are not durations", () => {
  for (const change of [
    { events: [{ event: "interrupted" }] },
    { started_at: null },
    { finished_at: null },
    { finished_at: "invalid" },
    { finished_at: "2020-01-01" },
  ]) {
    const job = { ...run("b"), ...change };
    assert.equal(elapsed(job), null);
    assert.equal(durationDelta(run("a"), job), "Unavailable");
  }
});

test("no speed claim across status, template, target, inventory or revision changes", () => {
  const a = run("a");
  assert.equal(durationDelta(a, run("b", "failed")), "Not comparable");
  for (const change of [
    { id: "new" },
    { inventory: { id: "old" } },
    { target_group: "other" },
    { target_hosts: [] },
    { revision: "other" },
  ]) {
    const b = run("b");
    Object.assign(b.template, change);
    assert.equal(durationDelta(a, b), "Not comparable");
  }
});

test("output comparisons preserve whitespace and distinguish a missing stream", () => {
  assert.deepEqual(outputDifference("", ""), { state: "Unavailable" });
  assert.deepEqual(outputDifference("ok", "ok"), { state: "Identical" });
  assert.equal(outputDifference("ok", "ok\n").line, 1);
  assert.equal(outputDifference("ok\n", "ok\nmore").left, "End of output");
  assert.equal(outputDifference("ok\nline", "ok\n line").line, 2);
  assert.equal(outputDifference("ok\n\n", "ok\n\nX").line, 3);
});

test("very long retained logs produce bounded excerpts at the first mismatch", () => {
  const prefix = "x".repeat(99999);
  const diff = outputDifference(prefix + "a", prefix + "b");
  assert.equal(diff.state, "Different");
  assert.equal(diff.line, 1);
  assert.ok(diff.left.length < 240 && diff.right.length < 240);
  assert.notEqual(diff.left, diff.right);
  assert.equal(
    outputDifference("\n".repeat(99999) + "a", "\n".repeat(99999) + "b").line,
    100000,
  );
});

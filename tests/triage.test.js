import assert from "node:assert/strict";
import { test } from "node:test";

import { failureReason, failureRows } from "../frontend/triage.js";

function job(id, status, overrides = {}) {
  return {
    id,
    status,
    started_at: "2026-03-01T10:00:00+00:00",
    created_at: "2026-03-01T09:59:59+00:00",
    finished_at: "2026-03-01T10:00:01+00:00",
    return_code: null,
    output: "",
    events: [],
    template: {
      id: "local-smoke",
      name: "Smoke check",
      group: "Diagnostics",
      target_group: "control",
    },
    ...overrides,
  };
}

test("only failed and timed-out jobs enter Triage, newest first", () => {
  const running = job("run", "running");
  const failed = job("fail", "failed");
  const cancelled = job("cancel", "cancelled");
  const timeout = job("timeout", "timed_out");
  const success = job("success", "succeeded");
  const queued = job("queued", "queued");
  assert.deepEqual(
    failureRows([running, failed, cancelled, timeout, success, queued]).map(
      ({ id }) => id,
    ),
    ["fail", "timeout"],
  );
});

test("only recorded metadata supplies reasons; do not infer a root cause", () => {
  assert.equal(failureReason(job("x", "timed_out")).kind, "timeout");
  const interrupted = failureReason(
    job("x", "failed", { events: [{ event: "interrupted" }] }),
  );
  assert.equal(interrupted.kind, "interrupted");
  assert.doesNotMatch(interrupted.hint, /startup|restart|shutdown/i);
  assert.equal(
    failureReason(job("x", "failed", { started_at: null })).label,
    "No recorded start",
  );
  assert.equal(
    failureReason(job("x", "failed", { return_code: 2 })).label,
    "Exit code 2",
  );
  assert.equal(
    failureReason(
      job("x", "failed", { return_code: 0, output: "fatal: timeout" }),
    ).kind,
    "unknown",
  );
  assert.equal(
    failureReason(job("x", "failed", { return_code: "2" })).kind,
    "unknown",
  );
});

test("a started event is evidence even on old runs without a start timestamp", () => {
  const record = job("x", "failed", {
    started_at: null,
    return_code: 7,
    events: [{ event: "started" }],
  });
  assert.equal(failureReason(record).label, "Exit code 7");
});

test("previous success means earlier, nearest, and the same stable template ID", () => {
  const fail = job("fail", "failed");
  const different = job("unrelated", "succeeded", {
    template: {
      ...fail.template,
      id: "custom-other",
      name: fail.template.name,
    },
  });
  const renamed = job("renamed", "succeeded", {
    template: { ...fail.template, name: "Old smoke check" },
  });
  const old = job("old", "succeeded");
  const newer = job("newer", "succeeded");
  assert.equal(
    failureRows([newer, fail, different, renamed, old])[0].baselineId,
    "renamed",
  );
  assert.equal(failureRows([newer, fail, different])[0].baselineId, null);
});

test("the projection never reproduces logs or actor details", () => {
  const record = job("failed", "failed", {
    output: "fatal: EXAMPLE_TEST_KEY=DO_NOT_COPY",
    events: [{ event: "queued", actor: { name: "LOCAL_ACTOR_SENTINEL" } }],
  });
  const rows = failureRows([record]);
  assert.equal(rows[0].hasOutput, true);
  assert.equal(rows[0].at, record.finished_at);
  assert.doesNotMatch(
    JSON.stringify(rows),
    /DO_NOT_COPY|LOCAL_ACTOR_SENTINEL|fatal/,
  );
  assert.equal(
    failureRows([job("old", "failed", { finished_at: null })])[0].at,
    record.created_at,
  );
});

test("a timed-out execution can have useful evidence without a prior baseline or output", () => {
  const [row] = failureRows([job("one", "timed_out")]);
  assert.equal(row.hasOutput, false);
  assert.equal(row.baselineId, null);
  assert.match(row.reason.hint, /deadline/);
});

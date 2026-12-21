import test from "node:test";
import assert from "node:assert/strict";
import {
  collisionPeersByTime,
  compareReceiptFingerprints,
  describeDecision,
  describeReceipt,
  projectedDates,
  projectionRows,
  renderCollisionCoverage,
  renderProjection,
} from "../frontend/planning-view.js";

test("deduplicates projected occurrences and orders them chronologically", () => {
  const early = "2026-03-23T09:00:00+00:00";
  const late = "2026-04-27T08:00:00+00:00";
  assert.deepEqual(projectedDates([late, early, late]), [early, late]);
});

test("queued does not mean success; missed decisions have distinct explanations", () => {
  assert.match(describeDecision("enqueued").join(" "), /not a run result/);
  assert.match(describeDecision("worker_busy")[0], /Worker busy/);
  assert.match(describeDecision("before_scheduler_start")[0], /Before startup/);
  assert.match(
    describeDecision("past_dispatch_window")[0],
    /Dispatch window passed/,
  );
  assert.equal(describeDecision("new status")[0], "Decision unavailable");
});

test("unknown decision names do not resolve inherited object properties", () => {
  for (const decision of ["constructor", "__proto__", "toString", ["enqueued"]])
    assert.deepEqual(describeDecision(decision), [
      "Decision unavailable",
      "No explanation is available for this entry.",
    ]);
});

test("maintenance annotates but never hides projected dates and cannot add dates", () => {
  const ordinary = "2026-03-23T09:00:00+00:00";
  const blocked = "2026-03-24T09:00:00+00:00";
  const irrelevant = "2026-03-25T09:00:00+00:00";
  assert.deepEqual(
    projectionRows([blocked, ordinary, blocked], [blocked, irrelevant]),
    [
      { value: ordinary, skipped: false },
      { value: blocked, skipped: true },
    ],
  );
  assert.match(
    describeDecision("maintenance_window").join(" "),
    /Skipped.*Maintenance.*Not replayed/,
  );
});

test("collision radar keys by instant across time zones, not by clock text", () => {
  const peers = collisionPeersByTime([
    {
      scheduled_for: "2026-03-23T09:00:00Z",
      schedules: [{ id: "eu", name: "Europe", timezone: "Europe/Paris" }],
    },
    {
      scheduled_for: "2026-03-23T05:00:00-04:00",
      schedules: [{ id: "us", name: "US", timezone: "America/New_York" }],
    },
    { scheduled_for: "not-an-instant", schedules: [] },
  ]);
  assert.equal(peers.size, 1);
  assert.deepEqual(
    [...peers.get(Date.parse("2026-03-23T10:00:00+01:00")).keys()],
    ["eu", "us"],
  );
  assert.equal(collisionPeersByTime().size, 0);
});

test("receipt keeps current linked-run state and valid snapshot digest distinct", () => {
  const digest = "d".repeat(64);
  assert.deepEqual(
    describeReceipt({
      decision: "enqueued",
      job_id: "job-id",
      receipt: { job_status: "running", snapshot_revision: digest },
    }),
    { status: "Running", revision: digest },
  );
  assert.deepEqual(
    describeReceipt({
      decision: "enqueued",
      job_id: "job-id",
      receipt: { job_status: "bad", snapshot_revision: "secret" },
    }),
    { status: "State unavailable", revision: null },
  );
});

test("array status is not a recorded linked-run result", () => {
  assert.equal(
    describeReceipt({
      decision: "enqueued",
      job_id: "job-id",
      receipt: { job_status: ["succeeded"] },
    }).status,
    "State unavailable",
  );
});

test("receipt reports known skips separately from an unavailable linked run", () => {
  assert.deepEqual(describeReceipt({ decision: "worker_busy" }), {
    status: "No run linked",
    revision: null,
  });
  assert.deepEqual(describeReceipt({ decision: "enqueued" }), {
    status: "Linked run unavailable",
    revision: null,
  });
});

test("two receipts compare captured fingerprints only, with missing evidence unknown", () => {
  const receipt = (digest, decision, status) => ({
    job_id: "job-id",
    decision,
    receipt: { job_status: status, snapshot_revision: digest },
  });
  const a = receipt("a".repeat(64), "enqueued", "failed");
  assert.equal(
    compareReceiptFingerprints(
      a,
      receipt("a".repeat(64), "enqueued", "succeeded"),
    ),
    "Same",
  );
  assert.equal(
    compareReceiptFingerprints(
      a,
      receipt("b".repeat(64), "enqueued", "failed"),
    ),
    "Different",
  );
  assert.equal(
    compareReceiptFingerprints(a, { decision: "worker_busy" }),
    "Unknown",
  );
  assert.equal(
    compareReceiptFingerprints(a, receipt("invalid", "enqueued", null)),
    "Unknown",
  );
});

test("collision coverage marks only server-confirmed and strictly out-of-horizon dates", () => {
  class Element {
    children = [];
    append(...children) {
      this.children.push(...children);
    }
    replaceChildren(...children) {
      this.children = children;
    }
  }
  globalThis.document = { createElement: () => new Element() };
  const list = new Element();
  const status = new Element();
  const day29 = "2026-03-28T08:30:00+00:00";
  const day30 = "2026-03-29T08:30:00+00:00";
  const day31 = "2026-03-30T08:30:00+00:00";
  const maintenance = "2026-03-31T08:30:00+00:00";
  const ordinary = "2026-03-27T08:30:00+00:00";
  const dates = [day31, day30, day29, maintenance, ordinary];
  const covered = {
    status: "available",
    horizon_end: day30,
    checked_occurrences: [day29, day30],
  };
  const markings = () =>
    list.children.map((row) =>
      row.children.slice(1).map((child) => child.textContent),
    );
  renderProjection(list, dates, "Europe/Paris", [maintenance], [], covered);
  assert.deepEqual(markings(), [
    [],
    ["Checked by collision radar"],
    ["Checked by collision radar"],
    ["Outside collision radar horizon"],
    ["Would skip · Maintenance"],
  ]);
  const exactMarkings = markings();
  renderProjection(list, dates, "Europe/Paris", [maintenance], [], {
    ...covered,
    horizon_end: day30.replace("+00:00", ".123456+00:00"),
  });
  assert.deepEqual(markings(), exactMarkings);
  assert.match(list.children[1].children[0].textContent, /9:30/);
  assert.match(list.children[2].children[0].textContent, /10:30/);
  renderCollisionCoverage(status, covered);
  assert.equal(status.hidden, true);

  const actualPeer = [
    {
      scheduled_for: day30,
      schedules: [{ id: "fixture", name: "Synthetic peer", timezone: "UTC" }],
    },
  ];
  renderProjection(list, [day30], "UTC", [], actualPeer);
  assert.equal(list.children[0].children.length, 2);
  assert.match(
    list.children[0].children[1].children[0].textContent,
    /Shared worker risk/,
  );
  renderCollisionCoverage(status);
  assert.equal(status.hidden, true);

  for (const [missing, expected] of [
    [
      { status: "unavailable", horizon_end: null, checked_occurrences: [] },
      /radar unavailable/,
    ],
    [
      { status: "not_applicable", horizon_end: null, checked_occurrences: [] },
      /does not apply/,
    ],
    [
      { ...covered, horizon_end: "2026-02-31T08:30:00+00:00" },
      /radar unavailable/,
    ],
  ]) {
    renderProjection(list, [day29, day31], "UTC", [], [], missing);
    assert.deepEqual(markings(), [[], []]);
    renderCollisionCoverage(status, missing);
    assert.equal(status.hidden, false);
    assert.match(status.textContent, expected);
  }
  renderProjection(list, [day29, day30], "UTC", [], [], {
    ...covered,
    checked_occurrences: [],
  });
  assert.deepEqual(markings(), [[], []]);
  renderCollisionCoverage(status);
  assert.equal(status.hidden, true);
  assert.equal(status.textContent, "");
  delete globalThis.document;
});

import assert from "node:assert/strict";
import test from "node:test";

import {
  exactReceipt,
  parseReceiptLink,
  receiptHref,
} from "../frontend/receipt-link.js";

const a = "schedule-11111111-1111-4111-8111-111111111111";
const b = "schedule-22222222-2222-4222-8222-222222222222";
const due = "2026-12-20T08:30:00+00:00";

test("the receipt fragment preserves exact schedule and canonical UTC due", () => {
  assert.deepEqual(parseReceiptLink(receiptHref(a, due)), {
    scheduleId: a,
    due,
  });
  assert.equal(parseReceiptLink("#schedules"), null);
  const target = parseReceiptLink(receiptHref(a, due));
  const entry = { scheduled_for: due };
  assert.equal(exactReceipt(target, b, [entry]), null);
  assert.equal(
    exactReceipt(target, a, [
      { scheduled_for: "2026-12-21T08:30:00+00:00" },
      entry,
    ]),
    entry,
  );
  assert.equal(
    exactReceipt(parseReceiptLink(receiptHref(b, due)), b, [entry]),
    entry,
  );
});

test("reject non-canonical, missing, duplicate and extra fragment parameters", () => {
  const valid = receiptHref(a, due);
  for (const hash of [
    "#schedules?",
    valid + "&schedule_id=" + a,
    valid + "&extra=1",
    valid.replace("%2B00%3A00", "Z"),
    valid.replace("%2B00%3A00", "+00%3A00"),
    valid.replace("12-20", "02-30"),
    valid.replace(a, "../jobs"),
  ])
    assert.deepEqual(parseReceiptLink(hash), {});
});

test("only one exact match in the existing ten rows is usable", () => {
  const target = parseReceiptLink(receiptHref(a, due));
  const entry = { scheduled_for: due };
  assert.equal(exactReceipt(target, a, [entry, entry]), null);
  assert.equal(exactReceipt(target, a, []), null);
  assert.equal(
    exactReceipt(target, a, [
      ...Array(10).fill({ scheduled_for: "other" }),
      entry,
    ]),
    null,
  );
});

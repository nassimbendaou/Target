import assert from "node:assert/strict";
import test from "node:test";

import { createPlanningView } from "../frontend/planning-view.js";
import { parseReceiptLink, receiptHref } from "../frontend/receipt-link.js";

class Element {
  children = [];
  value = "";
  get options() {
    return this.children;
  }
  dataset = {};
  append(...nodes) {
    this.children.push(...nodes);
  }
  after() {}
  replaceChildren(...nodes) {
    this.children = nodes;
    this.value = nodes[0]?.value ?? "";
  }
  addEventListener() {}
  setAttribute() {}
}
const flush = () => new Promise((resolve) => setImmediate(resolve));
const a = "schedule-11111111-1111-4111-8111-111111111111";
const b = "schedule-22222222-2222-4222-8222-222222222222";
const missing = "schedule-33333333-3333-4333-8333-333333333333";
const due = "2026-12-20T08:30:00+00:00";
const absent = "2026-12-21T08:30:00+00:00";
const schedules = [a, b].map((id) => ({
  id,
  name: id,
  rule: { timezone: "UTC" },
}));

test("Planning reuses bounded exact reads and discards late navigation and session results", async () => {
  const elements = new Map();
  const element = (id) => {
    if (!elements.has(id)) elements.set(id, new Element());
    return elements.get(id);
  };
  Object.assign(globalThis, {
    document: { getElementById: element, createElement: () => new Element() },
    window: { addEventListener() {} },
    location: { hash: "#schedules" },
    Option: class {
      constructor(text, value) {
        Object.assign(this, { text, value });
      }
    },
  });
  const calls = [];
  let releaseA;
  function api(path, { acceptResponse }) {
    calls.push(path);
    const id = path.includes(a) ? a : b;
    const body = path.endsWith("limit=10")
      ? {
          entries: [
            {
              scheduled_for: due,
              recorded_at: due,
              decision: id === a ? "worker_busy" : "maintenance_window",
            },
          ],
        }
      : { occurrences: [] };
    const response = { ok: true, json: async () => body };
    if (path.includes(a) && path.endsWith("limit=10"))
      return new Promise((resolve, reject) => {
        releaseA = () =>
          acceptResponse() ? resolve(response) : reject(new Error("stale"));
      });
    return Promise.resolve(response);
  }
  const planning = createPlanningView({
    api,
    openRun() {
      assert.fail("auto-opened a job");
    },
  });
  function navigate(hash) {
    location.hash = hash;
    planning.setReceiptRoute(parseReceiptLink(hash));
    planning.update(schedules, true);
  }
  navigate(receiptHref(a, due));
  await flush();
  assert.equal(element("planning-journal").children.length, 0);
  navigate(receiptHref(b, due));
  await flush();
  const exact = element("planning-journal").children[0];
  assert.ok(exact);
  assert.match(exact.children[0].children[2].textContent, /Maintenance/);
  assert.equal(exact.children[1].open, true);
  releaseA();
  await flush();
  assert.equal(element("planning-journal").children[0], exact);
  navigate(receiptHref(b, absent));
  await flush();
  assert.equal(element("planning-status").textContent, "Receipt unavailable.");
  assert.equal(element("planning-journal").children.length, 0);
  assert.equal(element("planning-back").hidden, false);
  const oldCalls = calls.length;
  navigate(receiptHref(missing, due));
  navigate("#schedules?schedule_id=bad");
  await flush();
  assert.equal(calls.length, oldCalls);
  assert.equal(element("planning-status").textContent, "Receipt unavailable.");
  navigate(receiptHref(a, due));
  await flush();
  planning.clear();
  releaseA();
  await flush();
  assert.equal(element("planning-journal").children.length, 0);
  assert.equal(element("planning-status").textContent, "Receipt unavailable.");
  assert.ok(
    calls.every((path) => /\/(preview\?count=5|journal\?limit=10)$/.test(path)),
  );
});

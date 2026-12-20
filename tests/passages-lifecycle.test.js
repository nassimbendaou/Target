import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { createPassagesView } from "../frontend/passages-view.js";

class Element extends EventTarget {
  children = [];
  attributes = new Map();
  isConnected = true;
  append(...items) {
    this.children.push(...items);
  }
  replaceChildren(...items) {
    this.children = items;
  }
  setAttribute(name, value) {
    this.attributes.set(name, value);
  }
  getAttribute(name) {
    return this.attributes.get(name);
  }
  removeAttribute(name) {
    this.attributes.delete(name);
  }
  focus() {
    document.activeElement = this;
  }
}

const app = readFileSync(
  new URL("../frontend/app.js", import.meta.url),
  "utf8",
);
const api = app.slice(
  app.indexOf("async function api("),
  app.indexOf("function showView("),
);
const tick = () => new Promise((resolve) => setImmediate(resolve));
const reply = (status, json) => ({
  status,
  ok: status < 400,
  json: async () => json,
});
const matches = (title, mode = "lexical") => ({
  mode,
  passages: [{ kind: "decision", title, text: title }],
});

test("in-flight keyword takeover uses same scope once and fences stale responses before auth processing", async () => {
  const pending = [];
  const sandbox = {
    session: { csrf: "synthetic" },
    updateSession(value) {
      sandbox.session = value;
    },
    fetch(path, options) {
      return new Promise((resolve) => pending.push({ path, options, resolve }));
    },
  };
  Object.assign(globalThis, {
    document: { createElement: () => new Element(), activeElement: null },
    location: { hash: "#schedules" },
  });
  const receipt = new Element();
  receipt.open = true;
  const entry = {
    scheduled_for: "2026-04-06T09:00:00+00:00",
    job_id: "12345678-9abc-4def-abcd-123456789abc",
  };
  const jumps = [];
  const section = createPassagesView({
    api: runInNewContext(api + "\napi", sandbox),
    scheduleId: "schedule-fixture",
    entry,
    receipt,
    decision: new Element(),
    openRun(jobId, eventId) {
      assert.equal(jobId, entry.job_id);
      assert.equal(eventId, 8);
      return new Promise((resolve) => jumps.push(resolve));
    },
  });
  const [form, status, hits, navigationStatus] = section.children.slice(2);
  const [label, submit, keyword] = form.children;
  const [input] = label.children;
  const dispatch = (node, name) => node.dispatchEvent(new Event(name));
  const search = (value) => {
    input.value = value;
    dispatch(input, "input");
    dispatch(form, "submit");
  };
  search("  worker busy  ");
  assert.equal(submit.disabled, true);
  assert.equal(keyword.type, "button");
  assert.equal(keyword.hidden, false);
  keyword.focus();
  dispatch(keyword, "click");
  dispatch(keyword, "click");
  assert.equal(pending.length, 2);
  assert.equal(pending[0].path, pending[1].path);
  assert.deepEqual(JSON.parse(pending[0].options.body), {
    scheduled_for: entry.scheduled_for,
    query: "worker busy",
  });
  assert.deepEqual(JSON.parse(pending[1].options.body), {
    scheduled_for: entry.scheduled_for,
    query: "worker busy",
    keyword_only: true,
  });
  pending[1].resolve(reply(200, matches("Keyword")));
  await tick();
  assert.equal(hits.children[0].children[0].textContent, "Keyword");
  assert.equal(document.activeElement, input);
  pending[0].resolve(reply(200, matches("Stale", "reranked")));
  await tick();
  assert.equal(hits.children[0].children[0].textContent, "Keyword");

  search("maintenance");
  dispatch(keyword, "click");
  pending[2].resolve(reply(401, {}));
  await tick();
  assert.ok(sandbox.session);
  pending[3].resolve(reply(200, matches("Fresh")));
  await tick();
  assert.equal(hits.children[0].children[0].textContent, "Fresh");

  search("closed receipt");
  receipt.open = false;
  dispatch(receipt, "toggle");
  pending[4].resolve(reply(401, {}));
  await tick();
  assert.ok(sandbox.session);
  assert.equal(hits.children.length, 0);
  assert.equal(keyword.hidden, true);

  receipt.open = true;
  search("leave route");
  location.hash = "#jobs";
  dispatch(section, "reset-passages");
  pending[5].resolve(reply(200, matches("Wrong page")));
  await tick();
  assert.equal(hits.children.length, 0);
  assert.equal(status.textContent, "");

  location.hash = "#schedules";
  search("active expiry");
  pending[6].resolve(reply(401, {}));
  await tick();
  assert.equal(sandbox.session, null);
  assert.equal(jumps.length, 0, "search must not auto-open a job");

  sandbox.session = { csrf: "synthetic" };
  search("ranked linked event");
  pending.at(-1).resolve(
    reply(200, {
      mode: "reranked",
      passages: [
        {
          kind: "run_event",
          job_id: entry.job_id,
          event_id: 8,
          title: "Synthetic evidence",
          text: "Synthetic evidence",
        },
      ],
    }),
  );
  await tick();
  dispatch(keyword, "click");
  pending.at(-1).resolve(reply(500, {}));
  await tick();
  assert.match(status.textContent, /previous suggestions are unchanged/);

  const jump = hits.children[0].children[2];
  dispatch(jump, "click");
  jumps[0](false);
  await tick();
  assert.match(navigationStatus.textContent, /Could not open event #8 in Jobs/);
  dispatch(jump, "click");
  location.hash = "#jobs";
  jumps[1](false);
  await tick();
  assert.equal(navigationStatus.textContent, "");
});

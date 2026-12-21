import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";

import {
  replaceTemplateOptions,
  templateOptionLabels,
} from "../frontend/template-options.js";

const template = (id, name, kind = "custom", available = true) => ({
  id,
  name,
  kind,
  available,
});
const provided = template("provided-smoke", "Local smoke check", "builtin");
const custom = template("custom-smoke", "Local smoke check");
const sameKind = template("custom-alt", "Local smoke check");

test("duplicate names identify provided, custom, same-kind and unknown options without renaming unique names", () => {
  assert.deepEqual(templateOptionLabels([provided, custom]), [
    ["provided-smoke", "Local smoke check · Provided"],
    ["custom-smoke", "Local smoke check · Custom"],
  ]);
  assert.deepEqual(
    templateOptionLabels([
      provided,
      custom,
      sameKind,
      template("unknown-fixture", "Local smoke check", "other"),
      template("plain", "Unique template"),
    ]),
    [
      ["provided-smoke", "Local smoke check · Provided"],
      ["custom-smoke", "Local smoke check · Custom · custom-smoke"],
      ["custom-alt", "Local smoke check · Custom · custom-alt"],
      ["unknown-fixture", "Local smoke check · unknown-fixture"],
      ["plain", "Unique template"],
    ],
  );
  const labels = new Map(
    templateOptionLabels([
      provided,
      custom,
      template("plain", "Local smoke check · Provided"),
    ]),
  );
  assert.equal(labels.get("plain"), "Local smoke check · Provided");
  assert.notEqual(labels.get("provided-smoke"), labels.get("plain"));
});

test("native option labels remain text, exact selected ID wins, and stale IDs fall back to the placeholder", () => {
  globalThis.Option = class {
    constructor(text, value) {
      Object.assign(this, { text, value });
    }
  };
  const chooser = {
    replaceChildren(...options) {
      this.options = options;
    },
  };
  const literal = template("literal", "<em>Check & observe</em>");
  replaceTemplateOptions(chooser, [provided, custom, literal], custom.id);
  assert.equal(chooser.value, custom.id);
  assert.equal(chooser.options[2].value, custom.id);
  assert.equal(chooser.options[3].text, literal.name);
  replaceTemplateOptions(chooser, [provided, literal], custom.id);
  assert.equal(chooser.value, "");
  assert.equal(chooser.options[0].value, "");
  assert.equal(chooser.options[0].disabled, true);
  delete globalThis.Option;
});

test("launch catalog picks an initial default but never auto-substitutes a removed duplicate", async () => {
  const app = readFileSync(
    new URL("../frontend/app.js", import.meta.url),
    "utf8",
  );
  const block = app.slice(
    app.indexOf("async function loadCatalog("),
    app.indexOf("function date("),
  );
  const guard = app.slice(
    app.indexOf("function updateLaunchSelection("),
    app.indexOf("async function launch("),
  );
  const chooser = {
    disabled: false,
    value: "",
    replaceChildren(...options) {
      this.options = options;
    },
  };
  const launch = {};
  globalThis.Option = class {
    constructor(text, value) {
      Object.assign(this, { text, value });
    }
  };
  try {
    let offered = [provided, custom];
    const noop = () => {};
    const context = runInNewContext(
      block + "\n" + guard + "\n({ loadCatalog, updateLaunchSelection });",
      {
        session: {},
        catalog: null,
        elements: { launchTemplate: chooser, launch },
        api: async () => ({
          ok: true,
          json: async () => ({ templates: offered, inventories: [{}] }),
        }),
        replaceTemplateOptions,
        updateFilters: noop,
        templateView: { render: noop },
        schedulesView: { updateCatalog: noop },
        renderInventory: noop,
        render: noop,
      },
    );
    await context.loadCatalog();
    assert.equal(chooser.value, provided.id);
    chooser.value = custom.id;
    offered = [custom, provided];
    await context.loadCatalog();
    assert.equal(chooser.value, custom.id);
    offered = [provided, { ...custom, available: false }];
    await context.loadCatalog();
    context.updateLaunchSelection();
    assert.equal(chooser.value, "");
    assert.equal(launch.disabled, true);
    await context.loadCatalog();
    assert.equal(chooser.value, "");
    chooser.value = provided.id;
    context.updateLaunchSelection();
    assert.equal(launch.disabled, false);
  } finally {
    delete globalThis.Option;
  }
});

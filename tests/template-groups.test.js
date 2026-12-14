import assert from "node:assert/strict";
import { test } from "node:test";

import { groupTemplates } from "../frontend/template-groups.js";

const local = { id: "local", name: "Local development" };
const jobs = [
  { id: "x", name: "Zulu", group: "all", inventory: local },
  { id: "y", name: "Alpha", group: "Operations", inventory: local },
  { id: "z", name: "Aardvark", group: "all", inventory: local },
];

test("workflow grouping treats a custom group named all as a literal label", () => {
  const result = groupTemplates(jobs, "group");
  const all = result.find(({ label }) => label === "all");
  assert.deepEqual(
    all.templates.map(({ id }) => id),
    ["z", "x"],
  );
  assert.equal(result.length, 2);
  assert.deepEqual(
    jobs.map(({ id }) => id),
    ["x", "y", "z"],
  );
});

test("inventory grouping combines workflows without changing their definitions", () => {
  const result = groupTemplates(jobs, "inventory");
  assert.equal(result.length, 1);
  assert.equal(result[0].label, "Local development");
  assert.deepEqual(
    result[0].templates.map(({ group }) => group),
    ["all", "Operations", "all"],
  );
});

test("different inventory IDs do not merge just because their display names match", () => {
  const result = groupTemplates(
    [
      ...jobs,
      {
        id: "other",
        name: "Beta",
        group: "Operations",
        inventory: { ...local, id: "other" },
      },
    ],
    "inventory",
  );
  assert.equal(result.length, 2);
  assert.deepEqual(
    result.map(({ templates }) => templates.length).sort(),
    [1, 3],
  );
  assert.deepEqual(groupTemplates([], "inventory"), []);
});

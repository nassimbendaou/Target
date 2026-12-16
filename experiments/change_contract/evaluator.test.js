import { readFileSync } from "node:fs";
import assert from "node:assert/strict";
import { test } from "node:test";
import { evaluateCase } from "./evaluator.js";

const cases = JSON.parse(readFileSync(new URL("./cases.json", import.meta.url)));
test("frozen scenarios are distinct and deterministic when receipt order changes", () => {
  assert.equal(new Set(cases.map(({ id }) => id)).size, 12);
  for (const input of cases) {
    const initial = JSON.stringify(input);
    assert.deepEqual(evaluateCase(input), evaluateCase({ ...input, observations: [...input.observations].reverse() }));
    assert.equal(JSON.stringify(input), initial);
  }
});
test("duplicate observation IDs cannot support an all-green result", () => {
  const input = cases[0];
  const duplicate = { ...input, observations: [...input.observations, input.observations[0]] };
  assert.equal(evaluateCase(duplicate).verdict, "indeterminate");
  assert.equal(evaluateCase(duplicate).targets[0].reason, "invalid_observation");
});
test("malformed calendar dates are rejected rather than normalized", () => {
  const input = cases[0];
  assert.equal(evaluateCase({ ...input, contract: { ...input.contract, frozen_at: "2026-11-31T23:59:59Z" } }).reason, "invalid_contract");
});

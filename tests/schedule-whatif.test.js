import assert from "node:assert/strict";
import test from "node:test";

import {
  describeGap,
  formatComparisonTime,
} from "../frontend/schedule-whatif.js";

test("planned intervals display actual elapsed duration without rounding", () => {
  for (const hours of [24, 95, 96, 97]) {
    assert.equal(describeGap(hours * 3600), `${hours} h`);
  }
  assert.equal(describeGap(3600 + 60 + 2), "1 h 1 min 2 s");
});

test("comparison timestamps show actual offset on each side of DST", () => {
  assert.match(
    formatComparisonTime("2026-03-27T08:00:00Z", "Europe/Paris"),
    /\+0?1/,
  );
  assert.match(
    formatComparisonTime("2026-03-31T07:00:00Z", "Europe/Paris"),
    /\+0?2/,
  );
});

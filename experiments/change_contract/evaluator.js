const UTC_SECONDS = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/;

function time(value) {
  if (typeof value !== "string" || !UTC_SECONDS.test(value)) return NaN;
  const epoch = Date.parse(value);
  return Number.isFinite(epoch) &&
    new Date(epoch).toISOString().replace(".000Z", "Z") === value
    ? epoch
    : NaN;
}

const label = (v) => typeof v === "string" && v.length > 0;
const reasonOrder = [
  "invalid_observation", "wrong_change", "wrong_version", "late_arrival",
  "pre_change_observation", "stale_observation",
];

export function evaluateCase(input) {
  const { id = null, contract: c, observations } = input ?? {};
  const frozen = time(c?.frozen_at);
  const started = time(c?.started_at);
  const completed = time(c?.completed_at);
  const reviewed = time(c?.reviewed_at);
  if (!c || !Array.isArray(c.targets) || !c.targets.length ||
      !c.targets.every(label) || new Set(c.targets).size !== c.targets.length ||
      !Array.isArray(observations) || !label(c.change_id) || !label(c.version) ||
      !(frozen < started && started <= completed && completed <= reviewed) ||
      !Number.isSafeInteger(c.max_age_seconds) || c.max_age_seconds <= 0 ||
      c.max_age_seconds > Math.floor(Number.MAX_SAFE_INTEGER / 1000)) {
    return { id, verdict: "indeterminate", reason: "invalid_contract", targets: [] };
  }

  const counts = new Map();
  for (const o of observations) {
    if (label(o?.id)) counts.set(o.id, (counts.get(o.id) ?? 0) + 1);
  }

  const targets = c.targets.map((target) => {
    const rejected = new Map();
    const pass = [];
    const fail = [];
    const row = (status, reason, refs) => ({
      target, status, reason, observation_ids: [...new Set(refs)].sort(),
    });
    for (const o of observations) {
      if (o?.target !== target) continue;
      const measured = time(o.measured_at);
      const received = time(o.received_at);
      let reason;
      if (!label(o.id) || counts.get(o.id) !== 1 ||
          !Number.isFinite(measured) || !Number.isFinite(received) || measured > received ||
          !["pass", "fail"].includes(o.outcome)) reason = "invalid_observation";
      else if (o.change_id !== c.change_id) reason = "wrong_change";
      else if (o.version !== c.version) reason = "wrong_version";
      else if (received > reviewed) reason = "late_arrival";
      else if (measured <= completed) reason = "pre_change_observation";
      else if (reviewed - measured > c.max_age_seconds * 1000) reason = "stale_observation";
      if (reason) {
        const ids = rejected.get(reason) ?? [];
        if (label(o.id)) ids.push(o.id);
        rejected.set(reason, ids);
      } else {
        (o.outcome === "pass" ? pass : fail).push(o.id);
      }
    }
    if (fail.length) return row("contradictory", pass.length ? "conflicting_observations" : "check_failed", [...pass, ...fail]);
    if (rejected.has("invalid_observation")) return row("indeterminate", "invalid_observation", rejected.get("invalid_observation"));
    if (pass.length) return row("verified", "confirmed", pass);
    for (const reason of reasonOrder) {
      if (rejected.has(reason)) return row("indeterminate", reason, rejected.get(reason));
    }
    return row("indeterminate", "missing_observation", []);
  });
  const verdict = targets.some((x) => x.status === "contradictory") ? "contradictory"
    : targets.every((x) => x.status === "verified") ? "verified" : "indeterminate";
  return { id, verdict, targets };
}

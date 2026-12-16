// The API returns at most 100 jobs, newest first. Only compare final evidence.
export function completedRuns(jobs) {
  return jobs.filter((job) =>
    ["succeeded", "failed", "cancelled", "timed_out"].includes(job.status),
  );
}

export function selectPair(runs, baselineId, candidateId) {
  if (!runs.length) return {};
  const candidate = runs.find((job) => job.id === candidateId) ?? runs[0];
  const others = runs.filter((job) => job.id !== candidate.id);
  const previous = runs
    .slice(runs.indexOf(candidate) + 1)
    .filter((job) => job.template.id === candidate.template.id);
  const baseline =
    others.find((job) => job.id === baselineId) ??
    previous.find((job) => job.status === "succeeded") ??
    previous[0] ??
    others.find((job) => job.template.id === candidate.template.id) ??
    others[0];
  return { baseline, candidate };
}

export function elapsed(job) {
  if (
    !job.started_at ||
    !job.finished_at ||
    job.events?.some((event) => event.event === "interrupted")
  )
    return null;
  const ms = Date.parse(job.finished_at) - Date.parse(job.started_at);
  return Number.isFinite(ms) && ms >= 0 ? ms : null;
}

export function formatTime(ms) {
  if (ms === null) return "Unavailable";
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(3)} s`;
}

export function durationDelta(baseline, candidate) {
  const before = elapsed(baseline);
  const after = elapsed(candidate);
  if (before === null || after === null) return "Unavailable";
  if (
    baseline.status !== "succeeded" ||
    candidate.status !== "succeeded" ||
    baseline.template.id !== candidate.template.id ||
    baseline.template.inventory.id !== candidate.template.inventory.id ||
    baseline.template.target_group !== candidate.template.target_group ||
    hostList(baseline) !== hostList(candidate) ||
    !baseline.template.revision ||
    baseline.template.revision !== candidate.template.revision
  )
    return "Not comparable";
  const delta = after - before;
  if (!delta) return "Same duration";
  return `${delta > 0 ? "+" : "−"}${formatTime(Math.abs(delta))}`;
}

function hostList(job) {
  return [...job.template.target_hosts].sort().join(", ");
}

export function compareFields(baseline, candidate) {
  const fields = [
    ["Status", (job) => job.status.replaceAll("_", " ")],
    ["Exit code", (job) => job.return_code],
    ["Template", (job) => job.template.name],
    ["Workflow group", (job) => job.template.group],
    ["Inventory", (job) => job.template.inventory.name],
    ["Target group", (job) => job.template.target_group],
    ["Hosts", hostList],
    ["Input revision", (job) => job.template.revision, true],
    ["Playbook", (job) => job.template.source_hashes?.["playbook.yml"], true],
    [
      "Inventory file",
      (job) => job.template.source_hashes?.["inventory.yml"],
      true,
    ],
    ["Config file", (job) => job.template.source_hashes?.["ansible.cfg"], true],
  ];
  return fields.map(([label, extract, hash = false]) => {
    const left = extract(baseline);
    const right = extract(candidate);
    const state =
      left == null || right == null
        ? "Unknown"
        : left === right
          ? "Same"
          : "Changed";
    return { label, left, right, state, hash };
  });
}

// Compare retained output verbatim, not normalized or parsed Ansible text.
// Bound the preview to the first mismatch, even with 100,000 one-line records.
export function outputDifference(left, right) {
  if (!left || !right) return { state: "Unavailable" };
  if (left === right) return { state: "Identical" };
  let index = 0;
  let line = 1;
  let start = 0;
  while (left[index] === right[index]) {
    if (left[index] === "\n") {
      line++;
      start = index + 1;
    }
    index++;
  }
  function excerpt(text) {
    if (index === text.length && index === start) return "End of output";
    const end = text.indexOf("\n", index);
    const from = Math.max(start, index - 75);
    const until = Math.min(end < 0 ? text.length : end, index + 140);
    return (
      (from > start ? "…" : "") +
      text.slice(from, until) +
      (until < (end < 0 ? text.length : end) ? "…" : end < 0 ? " [end]" : " ↵")
    );
  }
  return {
    state: "Different",
    line,
    left: excerpt(left),
    right: excerpt(right),
  };
}

// These are supported sequences of typed lifecycle records, not inferred steps.
// Unknown producer paths or missing/invalid records are deliberately not repaired.
const recordedPaths = {
  succeeded: ["queued,started,succeeded"],
  timed_out: ["queued,started,timed_out"],
  cancelled: [
    "queued,cancelled",
    "queued,started,cancellation_requested,cancelled",
  ],
  failed: [
    "queued,failed",
    "queued,started,failed",
    "queued,interrupted",
    "queued,started,interrupted",
    "queued,started,cancellation_requested,interrupted",
  ],
};
const recordedEventTypes = new Set(
  Object.values(recordedPaths).flatMap((options) =>
    options.flatMap((path) => path.split(",")),
  ),
);

function recordedPath(run) {
  if (
    !Object.hasOwn(recordedPaths, run?.status) ||
    !Array.isArray(run.events) ||
    run.events.length < 2 ||
    run.events.length > 4
  )
    return null;
  let previous = 0;
  const path = [];
  for (const event of run.events) {
    // IDs give recorder order; they need not be consecutive between jobs.
    if (
      !Number.isSafeInteger(event?.id) ||
      event.id <= previous ||
      !recordedEventTypes.has(event.event)
    )
      return null;
    path.push({ id: event.id, type: event.event });
    previous = event.id;
  }
  const signature = path.map(({ type }) => type).join(",");
  return recordedPaths[run.status].includes(signature) ? path : null;
}

export function compareRecordedLifecycle(baseline, candidate) {
  const left = recordedPath(baseline);
  const right = recordedPath(candidate);
  if (!left || !right) return { state: "unknown" };
  for (let index = 0; index < Math.min(left.length, right.length); index++) {
    if (left[index].type !== right[index].type)
      return {
        state: "different",
        step: index + 1,
        left: left[index],
        right: right[index],
      };
  }
  return { state: left.length === right.length ? "same" : "unknown" };
}

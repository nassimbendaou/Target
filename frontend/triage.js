// Reasons describe evidence already recorded by the local API, not an
// inferred root cause. Never copy log contents into the triage projection.
const reasons = {
  timeout: {
    label: "Timed out",
    hint: "Check the last task in the retained output before the deadline.",
  },
  interrupted: {
    label: "Interrupted",
    hint: "Target recorded an interruption before a normal completion was captured. Check the timeline and retained output for details.",
  },
  no_start: {
    label: "No recorded start",
    hint: "Check the timeline and any worker message before assuming Ansible ran.",
  },
  exit: {
    label: "Nonzero exit code",
    hint: "Start with the retained output, then compare the captured inputs.",
  },
  unknown: {
    label: "Cause not recorded",
    hint: "Check the timeline and retained output. Target has no reliable cause for this run.",
  },
};

export const triageCategories = Object.entries(reasons).map(([id, value]) => ({
  id,
  label: value.label,
}));

export function failureReason(job) {
  if (job.status !== "failed" && job.status !== "timed_out") return null;
  let kind;
  if (job.status === "timed_out") kind = "timeout";
  else if (job.events?.some((event) => event.event === "interrupted"))
    kind = "interrupted";
  else if (
    !job.started_at &&
    !job.events?.some((event) => event.event === "started")
  )
    kind = "no_start";
  else if (Number.isInteger(job.return_code) && job.return_code !== 0)
    kind = "exit";
  else kind = "unknown";
  return {
    ...reasons[kind],
    kind,
    label:
      kind === "exit" ? `Exit code ${job.return_code}` : reasons[kind].label,
  };
}

export function failureRows(jobs) {
  const priorSuccess = new Map();
  const rows = [];
  // The API returns newest first. Collecting oldest first finds the nearest
  // earlier success for each stable template ID, including renamed templates.
  for (let i = jobs.length - 1; i >= 0; i--) {
    const job = jobs[i];
    if (job.status === "succeeded") {
      priorSuccess.set(job.template.id, job.id);
      continue;
    }
    const reason = failureReason(job);
    if (!reason) continue;
    rows.push({
      id: job.id,
      name: job.template.name,
      group: job.template.group,
      target: job.template.target_group,
      at: job.finished_at || job.created_at,
      reason,
      baselineId: priorSuccess.get(job.template.id) ?? null,
      hasOutput: Boolean(job.output),
    });
  }
  return rows.reverse();
}

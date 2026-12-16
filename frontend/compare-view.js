import {
  completedRuns,
  selectPair,
  compareFields,
  durationDelta,
  elapsed,
  formatTime,
  outputDifference,
  compareRecordedLifecycle,
} from "./comparison.js";

const get = (id) => document.getElementById(id);
const left = get("baseline-run");
const right = get("candidate-run");
const changes = get("changes-only");
const hashes = get("show-hashes");
let runs = [];
let pair = {};
let requested = null;

export function compareFrom(candidateId, baselineId = null) {
  requested = { candidateId, baselineId };
  location.hash = "compare";
}

function describe(job) {
  return `${job.template.name} · ${job.id.slice(0, 8)}`;
}

function timestamp(job) {
  return new Date(job.created_at).toLocaleString(undefined, {
    dateStyle: "medium",
    timeStyle: "medium",
  });
}

function choices(select, selected, other) {
  select.replaceChildren(
    ...runs.map((run) => {
      const option = new Option(describe(run), run.id);
      option.title = `${timestamp(run)} · ${run.status.replaceAll("_", " ")}`;
      option.disabled = run.id === other.id;
      return option;
    }),
  );
  select.value = selected.id;
}

function renderCard(side, run) {
  const status = get(`${side}-status`);
  status.className = `status-pill status-${run.status}`;
  status.textContent = run.status.replaceAll("_", " ");
  get(`${side}-time`).textContent = timestamp(run);
  get(`${side}-duration`).textContent = formatTime(elapsed(run));
  get(`${side}-exit`).textContent = run.return_code ?? "—";
  get(`${side}-id`).textContent = run.id;
}

function renderFields() {
  const { baseline, candidate } = pair;
  const fields = compareFields(baseline, candidate);
  const modified = fields.filter((row) => row.state === "Changed").length;
  const unknown = fields.filter((row) => row.state === "Unknown").length;
  get("field-count").textContent =
    `${modified} changed · ${unknown} unknown · ${fields.length - modified - unknown} same`;
  const visible = fields.filter(
    (row) => !changes.checked || row.state !== "Same",
  );
  get("comparison-empty").hidden = visible.length > 0;
  get("comparison-fields").replaceChildren(
    ...visible.map(({ label, left, right, state, hash }) => {
      const row = document.createElement("tr");
      row.className = `evidence-${state.toLowerCase()}`;
      const title = document.createElement("th");
      title.scope = "row";
      title.textContent = label;
      row.append(title);
      for (const value of [left, right]) {
        const cell = document.createElement("td");
        if (hash && value) {
          cell.className = "digest";
          const collision =
            state === "Changed" && left.slice(0, 12) === right.slice(0, 12);
          cell.textContent =
            hashes.checked || collision ? value : `${value.slice(0, 12)}…`;
        } else cell.textContent = value ?? "Not recorded";
        row.append(cell);
      }
      const result = document.createElement("td");
      result.textContent = state;
      row.append(result);
      return row;
    }),
  );
}

const lifecycleLabels = {
  queued: "Run queued",
  started: "Execution started",
  cancellation_requested: "Cancellation requested",
  cancelled: "Run cancelled",
  succeeded: "Run succeeded",
  failed: "Run failed",
  timed_out: "Execution timed out",
  interrupted: "Run interrupted",
};

function showText(id, value) {
  const el = get(id);
  if (el.textContent !== value) el.textContent = value;
}

function renderLifecycle(baseline, candidate) {
  const result = compareRecordedLifecycle(baseline, candidate);
  const different = result.state === "different";
  for (const [side, event] of [
    ["baseline", result.left],
    ["candidate", result.right],
  ]) {
    showText(
      `${side}-lifecycle-event`,
      different ? `${lifecycleLabels[event.type]} · Event #${event.id}` : "",
    );
  }
  get("compare-lifecycle-events").hidden = !different;
  showText(
    "compare-lifecycle-status",
    different
      ? `First differing recorded event · Step ${result.step}`
      : result.state === "same"
        ? "Same recorded event sequence"
        : "Unknown: recorded events are insufficient to compare.",
  );
}

function renderPair() {
  const { baseline, candidate } = pair;
  choices(left, baseline, candidate);
  choices(right, candidate, baseline);
  renderCard("baseline", baseline);
  renderCard("candidate", candidate);
  renderFields();
  renderLifecycle(baseline, candidate);
  const delta = durationDelta(baseline, candidate);
  const diff = outputDifference(baseline.output, candidate.output);
  get("duration-delta").textContent = delta;
  get("output-state-compare").textContent = diff.line
    ? `First difference at line ${diff.line}`
    : diff.state;
  get("output-difference").hidden = !diff.line;
  get("baseline-output").textContent = diff.left ?? "";
  get("candidate-output").textContent = diff.right ?? "";
  get("compare-summary").textContent =
    `Comparing ${describe(baseline)} with ${describe(candidate)}. ` +
    `${get("field-count").textContent}. Duration: ${delta}. Output: ${diff.state}.`;
}

export function updateComparison(jobs, state) {
  const next = completedRuns(jobs);
  const same =
    next.length === runs.length &&
    next.every((job, i) => job.id === runs[i].id);
  if (
    state === "ready" &&
    same &&
    pair.baseline &&
    !requested &&
    !get("compare-workspace").hidden
  ) {
    runs = next;
    renderLifecycle(
      next.find((run) => run.id === pair.baseline.id),
      next.find((run) => run.id === pair.candidate.id),
    );
    return;
  }
  runs = next;
  const available = runs.length >= 2 && state === "ready";
  get("compare-workspace").hidden = !available;
  get("compare-placeholder").hidden = available;
  if (!available) {
    if (state === "signed-out") {
      pair = {};
      changes.checked = false;
      hashes.checked = false;
      requested = null;
      left.replaceChildren();
      right.replaceChildren();
      get("comparison-fields").replaceChildren();
      get("compare-lifecycle-events").hidden = true;
      for (const id of [
        "baseline-output",
        "candidate-output",
        "compare-summary",
        "duration-delta",
        "field-count",
        "output-state-compare",
        "compare-lifecycle-status",
        "baseline-lifecycle-event",
        "candidate-lifecycle-event",
        ...["baseline", "candidate"].flatMap((side) =>
          ["status", "time", "duration", "exit", "id"].map(
            (item) => `${side}-${item}`,
          ),
        ),
      ])
        get(id).textContent = "";
    }
    get("comparison-message").textContent =
      state === "loading"
        ? "Loading recent runs…"
        : state === "error"
          ? "Could not load recent runs. Refresh to try again."
          : "Two completed runs are needed. Queued and running jobs will appear once finished.";
    return;
  }
  const old = pair;
  pair = selectPair(
    runs,
    requested ? requested.baselineId : old.baseline?.id,
    requested?.candidateId ?? old.candidate?.id,
  );
  const replaced = requested
    ? pair.candidate.id !== requested.candidateId ||
      (requested.baselineId && pair.baseline.id !== requested.baselineId)
    : old.baseline &&
      (pair.baseline.id !== old.baseline.id ||
        pair.candidate.id !== old.candidate.id);
  get("selection-note").hidden = !replaced;
  requested = null;
  renderPair();
}

function choose(baselineId, candidateId) {
  pair = selectPair(runs, baselineId, candidateId);
  get("selection-note").hidden = true;
  renderPair();
}
left.addEventListener("change", () => choose(left.value, right.value));
right.addEventListener("change", () => choose(left.value, right.value));
get("swap-runs").addEventListener("click", () =>
  choose(right.value, left.value),
);
changes.addEventListener("change", renderFields);
hashes.addEventListener("change", renderFields);

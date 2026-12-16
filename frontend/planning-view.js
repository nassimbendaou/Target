import { createPassagesView } from "./passages-view.js";

const decisions = {
  maintenance_window: [
    "Skipped · Maintenance window",
    "This occurrence fell inside the schedule’s temporary window. Not replayed.",
  ],
  enqueued: ["Run queued", "Accepted for execution; this is not a run result."],
  worker_busy: [
    "Skipped · Worker busy",
    "Another run occupied the local worker. Not retried.",
  ],
  before_scheduler_start: [
    "Missed · Before startup",
    "The stored due time predates this scheduler startup. Not replayed.",
  ],
  past_dispatch_window: [
    "Missed · Dispatch window passed",
    "The scheduler arrived too late to dispatch this occurrence. Not retried.",
  ],
};

export function describeDecision(decision) {
  return (
    decisions[decision] ?? [
      "Decision unavailable",
      "No explanation is available for this entry.",
    ]
  );
}

export function projectedDates(values) {
  return [...new Set(values)].sort((a, b) => Date.parse(a) - Date.parse(b));
}

const runStates = {
  queued: "Queued",
  running: "Running",
  cancelling: "Cancelling",
  succeeded: "Succeeded",
  failed: "Failed",
  timed_out: "Timed out",
  cancelled: "Cancelled",
};

export function describeReceipt(entry) {
  const hasLinkedRun = Boolean(entry.job_id);
  const receipt = entry.receipt;
  const status = receipt?.job_status;
  const revision = receipt?.snapshot_revision;
  return {
    status: !hasLinkedRun
      ? entry.decision === "enqueued"
        ? "Linked run unavailable"
        : "No run linked"
      : Object.hasOwn(runStates, status)
        ? runStates[status]
        : "State unavailable",
    revision:
      hasLinkedRun &&
      typeof revision === "string" &&
      /^[a-f0-9]{64}$/.test(revision)
        ? revision
        : null,
  };
}

export function compareReceiptFingerprints(left, right) {
  const a = describeReceipt(left).revision;
  const b = describeReceipt(right).revision;
  return !a || !b ? "Unknown" : a === b ? "Same" : "Different";
}

function node(tag, value) {
  const item = document.createElement(tag);
  item.textContent = value;
  return item;
}

function time(value, zone, showSeconds = false) {
  const item = document.createElement("time");
  item.dateTime = value;
  try {
    item.textContent = new Intl.DateTimeFormat(undefined, {
      timeZone: zone,
      weekday: "short",
      month: "short",
      day: "numeric",
      year: "numeric",
      hour: "numeric",
      minute: "2-digit",
      ...(showSeconds ? { second: "2-digit" } : {}),
    }).format(new Date(value));
  } catch {
    item.textContent = value;
  }
  return item;
}

export function projectionRows(values, blocked = []) {
  const skips = new Set(blocked);
  return projectedDates(values).map((value) => ({
    value,
    skipped: skips.has(value),
  }));
}

export function collisionPeersByTime(collisions = []) {
  const slots = new Map();
  for (const { scheduled_for, schedules } of collisions) {
    const instant = Date.parse(scheduled_for);
    if (!Number.isFinite(instant)) continue;
    const peers = slots.get(instant) || new Map();
    for (const schedule of schedules) peers.set(schedule.id, schedule);
    slots.set(instant, peers);
  }
  return slots;
}

function collisionNote(value, peers) {
  const group = node("div", "");
  group.className = "planning-collision";
  group.append(node("strong", "Same-time schedules · Shared worker risk"));
  for (const { name, timezone } of peers.values()) {
    const detail = node("p", `${name} · `);
    detail.append(time(value, timezone), ` · ${timezone}`);
    group.append(detail);
  }
  return group;
}

export function renderProjection(
  list,
  values,
  zone,
  blocked = [],
  collisions = [],
) {
  const peersByTime = collisionPeersByTime(collisions);
  list.replaceChildren(
    ...projectionRows(values, blocked).map(({ value, skipped }) => {
      const item = document.createElement("li");
      item.append(time(value, zone));
      if (skipped) {
        const label = node("strong", "Would skip · Maintenance");
        label.className = "planning-maintenance";
        item.append(label);
      }
      const peers = peersByTime.get(Date.parse(value));
      if (!skipped && peers?.size) item.append(collisionNote(value, peers));
      return item;
    }),
  );
}

function createReceiptComparison(get) {
  const selectorA = get("receipt-compare-a");
  const selectorB = get("receipt-compare-b");
  const reset = get("receipt-compare-reset");
  const recap = get("receipt-compare-recap");
  const cards = get("receipt-compare-cards");
  let source = null;
  let entries = new Map();

  function card(entry, label) {
    const section = node("section", "");
    section.className = "receipt-compare-card";
    const title = node("h4", label);
    const scheduled = node("p", "");
    scheduled.append(time(entry.scheduled_for, "UTC", true), " UTC due");
    const recorded = node("p", "Recorded ");
    recorded.append(time(entry.recorded_at, "UTC", true), " UTC");
    const { status, revision } = describeReceipt(entry);
    const rows = document.createElement("dl");
    rows.append(
      node("dt", "Scheduler decision"),
      node("dd", describeDecision(entry.decision)[0]),
      node("dt", "Linked run · current state"),
      node("dd", status),
      node("dt", "Captured input fingerprint · SHA-256"),
    );
    const fingerprint = node("dd", "");
    fingerprint.append(
      revision ? node("code", revision) : node("span", "Unavailable"),
    );
    rows.append(fingerprint);
    section.append(title, scheduled, recorded, rows);
    return section;
  }

  function draw() {
    const left = entries.get(selectorA.value);
    const right = entries.get(selectorB.value);
    // Keep the selected option enabled, but prevent choosing the opposite side.
    for (const [select, other] of [
      [selectorA, selectorB],
      [selectorB, selectorA],
    ]) {
      for (const option of select.options)
        option.disabled = Boolean(
          option.value &&
          option.value === other.value &&
          option.value !== select.value,
        );
    }
    reset.disabled = !left && !right;
    cards.replaceChildren();
    if (entries.size < 2) {
      recap.textContent = "Two recorded occurrences are needed to compare.";
    } else if (!left || !right || left === right) {
      recap.textContent = "Choose two different receipts from this schedule.";
    } else {
      recap.textContent = `Captured fingerprints: ${compareReceiptFingerprints(left, right)}.`;
      cards.append(card(left, "Receipt A"), card(right, "Receipt B"));
    }
  }

  selectorA.addEventListener("change", draw);
  selectorB.addEventListener("change", draw);
  reset.addEventListener("click", () => {
    selectorA.value = "";
    selectorB.value = "";
    draw();
    selectorA.focus();
  });
  return {
    update(scheduleId, rows) {
      const current =
        source === scheduleId ? [selectorA.value, selectorB.value] : ["", ""];
      source = scheduleId;
      entries = new Map(rows.map((entry) => [entry.scheduled_for, entry]));
      for (const [index, select] of [selectorA, selectorB].entries()) {
        select.replaceChildren(
          new Option("Choose a receipt…", ""),
          ...Array.from(
            entries,
            ([key, entry]) =>
              new Option(
                `${time(key, "UTC", true).textContent} UTC · ${describeDecision(entry.decision)[0]}`,
                key,
              ),
          ),
        );
        select.value = entries.has(current[index]) ? current[index] : "";
        select.disabled = entries.size < 2;
      }
      draw();
    },
  };
}

export function createPlanningView({ api, openRun }) {
  const get = (id) => document.getElementById(id);
  const select = get("planning-schedule");
  const refresh = get("planning-refresh");
  const message = get("planning-status");
  const projection = get("planning-projection");
  const journal = get("planning-journal");
  const comparison = createReceiptComparison(get);
  const content = get("planning-content");
  let schedules = [];
  let generation = 0;
  let previous = "";
  let loaded = false;

  async function getJson(path) {
    const response = await api(path);
    if (!response.ok) throw new Error("Could not load planning");
    return response.json();
  }

  function showProjection(schedule, preview) {
    const zone = schedule.rule.timezone;
    const state =
      {
        enabled: "Enabled · projection only",
        paused: "Paused · hypothetical dates",
        review_required: "Review required · hypothetical dates",
      }[preview.state] ?? "Projection only";
    message.textContent = `${state} · ${zone}`;
    renderProjection(
      projection,
      preview.occurrences,
      zone,
      preview.maintenance_occurrences,
      preview.collisions,
    );
    const window = get("planning-maintenance-window");
    window.hidden = !preview.maintenance;
    window.replaceChildren();
    if (preview.maintenance)
      window.append(
        "Maintenance (UTC): ",
        time(preview.maintenance.starts_at, "UTC", true),
        " to ",
        time(preview.maintenance.ends_at, "UTC", true),
        " (end excluded).",
      );
    get("planning-no-projection").hidden = Boolean(preview.occurrences.length);
  }

  let peerPreviewRequest = 0;
  async function refreshPeerProjection(schedule) {
    const sequence = generation;
    const request = ++peerPreviewRequest;
    const current = () =>
      sequence === generation && request === peerPreviewRequest;
    try {
      const preview = await getJson(
        `/api/schedules/${encodeURIComponent(schedule.id)}/preview?count=5`,
      );
      if (current()) showProjection(schedule, preview);
    } catch {
      if (current())
        message.textContent =
          "Could not refresh the projection. Showing the previous dates; select Refresh planning to retry.";
    }
  }

  function scheduleSignature(schedule) {
    return schedule
      ? [
          schedule.id,
          schedule.name,
          schedule.version,
          schedule.next_run_at,
          schedule.last_occurrence_at,
          schedule.pause_reason,
        ]
      : null;
  }

  async function load() {
    const sequence = ++generation;
    loaded = false;
    const schedule = schedules.find(({ id }) => id === select.value);
    content.hidden = true;
    projection.replaceChildren();
    journal.replaceChildren();
    if (!schedule) {
      refresh.disabled = true;
      message.textContent =
        "Create a schedule to see its projected dates and recorded decisions.";
      return;
    }
    refresh.disabled = false;
    message.textContent = "Loading planning…";
    const base = `/api/schedules/${encodeURIComponent(schedule.id)}`;
    try {
      const [preview, history] = await Promise.all([
        getJson(`${base}/preview?count=5`),
        getJson(`${base}/journal?limit=10`),
      ]);
      if (sequence !== generation) return;
      showProjection(schedule, preview);
      get("planning-no-journal").hidden = Boolean(history.entries.length);
      comparison.update(schedule.id, history.entries);
      for (const entry of history.entries) {
        const item = document.createElement("li");
        const [title, detail] = describeDecision(entry.decision);
        item.className = "planning-decision-row";
        const decisionSummary = node("div", "");
        const description = node("p", detail);
        decisionSummary.append(
          time(entry.scheduled_for, "UTC"),
          " UTC (due)",
          node("strong", title),
          description,
        );
        const observed = node("p", "Recorded ");
        observed.className = "planning-note";
        observed.append(time(entry.recorded_at, "UTC"), " UTC");
        decisionSummary.append(observed);
        item.append(decisionSummary);
        const receipt = document.createElement("details");
        receipt.className = "planning-receipt";
        const summary = node("summary", "Occurrence receipt");
        const facts = document.createElement("dl");
        const row = (label, value) => facts.append(node("dt", label), value);
        const stamp = (value) => {
          const field = document.createElement("dd");
          field.append(time(value, "UTC", true), " UTC");
          return field;
        };
        row("Scheduled for", stamp(entry.scheduled_for));
        row("Decision recorded", stamp(entry.recorded_at));
        const decision = node("dd", title);
        decision.tabIndex = -1;
        row("Scheduler decision", decision);
        const values = describeReceipt(entry);
        row("Linked run · current state", node("dd", values.status));
        const digest = document.createElement("dd");
        digest.append(
          values.revision
            ? node("code", values.revision)
            : node(
                "span",
                entry.job_id
                  ? "Not available for this run"
                  : "No linked snapshot",
              ),
        );
        row("Captured input revision · SHA-256", digest);
        receipt.append(summary, facts);
        if (
          entry.job_id &&
          Object.hasOwn(runStates, entry.receipt?.job_status)
        ) {
          const inspect = node("button", "View run timeline");
          inspect.type = "button";
          inspect.className = "text-button";
          inspect.addEventListener("click", async () => {
            if (!(await openRun(entry.job_id)) && sequence === generation)
              message.textContent = "The linked run is unavailable.";
          });
          receipt.append(inspect);
        }
        receipt.append(
          createPassagesView({
            api,
            scheduleId: schedule.id,
            entry,
            decision,
            openRun,
          }),
        );
        item.append(receipt);
        journal.append(item);
      }
      content.hidden = false;
      loaded = true;
    } catch {
      if (sequence === generation)
        message.textContent =
          "Planning unavailable. Select Refresh planning to retry.";
    }
  }

  select.addEventListener("change", load);
  refresh.addEventListener("click", load);
  return {
    update(items, force = false) {
      const value = select.value;
      const before = schedules.find(({ id }) => id === value);
      const key = JSON.stringify(items.map(scheduleSignature));
      if (key === previous && !force) return;
      schedules = items;
      if (key !== previous) {
        select.replaceChildren(
          ...items.map(({ name, id }) => new Option(name, id)),
        );
        if (items.some(({ id }) => id === value)) select.value = value;
      }
      select.disabled = !items.length;
      previous = key;
      const after = items.find(({ id }) => id === select.value);
      if (
        force ||
        !loaded ||
        JSON.stringify(scheduleSignature(before)) !==
          JSON.stringify(scheduleSignature(after))
      ) {
        load();
      } else if (after) {
        // Peers can affect the collision projection, not this receipt's scope.
        // Leave the journal mounted so an open search keeps its draft and focus.
        refreshPeerProjection(after);
      }
    },
    clear() {
      generation++;
      schedules = [];
      comparison.update(null, []);
      previous = "";
      loaded = false;
      select.replaceChildren();
      select.disabled = true;
      refresh.disabled = true;
      content.hidden = true;
      projection.replaceChildren();
      journal.replaceChildren();
      message.textContent = "Loading planning…";
    },
  };
}

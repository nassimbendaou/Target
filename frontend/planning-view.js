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

export function createPlanningView({ api, openRun }) {
  const get = (id) => document.getElementById(id);
  const select = get("planning-schedule");
  const refresh = get("planning-refresh");
  const message = get("planning-status");
  const projection = get("planning-projection");
  const journal = get("planning-journal");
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
      get("planning-no-projection").hidden = Boolean(
        preview.occurrences.length,
      );
      get("planning-no-journal").hidden = Boolean(history.entries.length);
      for (const entry of history.entries) {
        const item = document.createElement("li");
        const [title, detail] = describeDecision(entry.decision);
        const description = node("p", detail);
        item.append(
          time(entry.scheduled_for, "UTC"),
          " UTC (due)",
          node("strong", title),
          description,
        );
        const observed = node("p", "Recorded ");
        observed.className = "planning-note";
        observed.append(time(entry.recorded_at, "UTC"), " UTC");
        item.append(observed);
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
        row("Scheduler decision", node("dd", title));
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
      const key = JSON.stringify(
        items.map(
          ({
            id,
            name,
            version,
            next_run_at,
            last_occurrence_at,
            pause_reason,
          }) => [
            id,
            name,
            version,
            next_run_at,
            last_occurrence_at,
            pause_reason,
          ],
        ),
      );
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
      if (!loaded || force || key !== "[]") load();
    },
    clear() {
      generation++;
      schedules = [];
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

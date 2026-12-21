import { exactReceipt, receiptHref } from "./receipt-link.js";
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
  if (typeof decision === "string" && Object.hasOwn(decisions, decision))
    return decisions[decision];
  return [
    "Decision unavailable",
    "No explanation is available for this entry.",
  ];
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
      : typeof status === "string" && Object.hasOwn(runStates, status)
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

const canonicalUtc =
  /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?\+00:00$/;

function coverageHorizon(coverage) {
  const end = coverage?.horizon_end;
  if (
    coverage?.status !== "available" ||
    typeof end !== "string" ||
    !canonicalUtc.test(end) ||
    !Array.isArray(coverage.checked_occurrences)
  )
    return NaN;
  const value = Date.parse(end);
  return Number.isFinite(value) &&
    new Date(value).toISOString().slice(0, 19) === end.slice(0, 19)
    ? value
    : NaN;
}

export function renderCollisionCoverage(note, coverage) {
  const text =
    coverage?.status === "not_applicable"
      ? "Collision radar does not apply to this projection."
      : coverage?.status === "unavailable" ||
          (coverage?.status === "available" &&
            !Number.isFinite(coverageHorizon(coverage)))
        ? "Collision radar unavailable for these projected dates."
        : "";
  if (note.textContent !== text) note.textContent = text;
  note.hidden = !text;
}

export function renderProjection(
  list,
  values,
  zone,
  blocked = [],
  collisions = [],
  coverage,
) {
  const horizon = coverageHorizon(coverage);
  const checked = new Set(
    Number.isFinite(horizon) ? coverage.checked_occurrences : [],
  );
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
      const instant = Date.parse(value);
      if (!skipped && Number.isFinite(horizon) && Number.isFinite(instant)) {
        const label =
          instant > horizon
            ? "Outside collision radar horizon"
            : checked.has(value)
              ? "Checked by collision radar"
              : "";
        if (label) {
          const note = node("p", label);
          note.className = "planning-note radar-coverage-mark";
          item.append(note);
        }
      }
      const peers = peersByTime.get(instant);
      if (!skipped && peers?.size) item.append(collisionNote(value, peers));
      return item;
    }),
  );
}

const reviewFields = [
  [
    "decision",
    "Recorded decision",
    (entry) => describeDecision(entry.decision)[0],
  ],
  [
    "revision",
    "Captured input fingerprint · SHA-256",
    (entry) =>
      describeReceipt(entry).revision ?? "Captured fingerprint unavailable",
  ],
  [
    "state",
    "Linked run · current state",
    (entry) => describeReceipt(entry).status,
  ],
];

function hasReviewField(entry, key) {
  if (key === "decision")
    return (
      typeof entry.decision === "string" &&
      Object.hasOwn(decisions, entry.decision)
    );
  if (key === "revision") return Boolean(describeReceipt(entry).revision);
  return (
    Boolean(entry.job_id) &&
    typeof entry.receipt?.job_status === "string" &&
    Object.hasOwn(runStates, entry.receipt.job_status)
  );
}

function createReceiptComparison(get) {
  const selectorA = get("receipt-compare-a");
  const selectorB = get("receipt-compare-b");
  const reset = get("receipt-compare-reset");
  const recap = get("receipt-compare-recap");
  const cards = get("receipt-compare-cards");
  const reviewPanel = node("div", "");
  cards.after(reviewPanel);
  let source = null;
  let entries = new Map();
  let activePair = "";
  let marked = [];

  function review(left, right) {
    const section = node("section", "");
    section.className = "receipt-compare-card receipt-review-path";
    const choices = node("fieldset", "");
    choices.className = "receipt-review-choices";
    const instructions = node(
      "p",
      "Mark the fields in the order you want to review them.",
    );
    instructions.id = "receipt-review-instructions";
    instructions.className = "planning-note";
    choices.setAttribute("aria-describedby", instructions.id);
    choices.append(node("legend", "Mark evidence in Receipt A"), instructions);
    const replay = node("button", "Replay on Receipt B");
    replay.type = "button";
    replay.className = "text-button";
    const feedback = node("p", "No review replayed.");
    feedback.setAttribute("role", "status");
    const result = node("ol", "");
    result.className = "receipt-review-result";
    const controls = [];
    function sync() {
      replay.disabled = !marked.length;
      for (const [key, order] of controls) {
        const position = marked.indexOf(key);
        order.textContent = position < 0 ? "" : ` · Step ${position + 1}`;
      }
    }
    for (const [key, label] of reviewFields) {
      if (!hasReviewField(left, key)) continue;
      const group = node("div", "");
      group.className = "receipt-review-choice";
      const field = node("label", "");
      const checkbox = node("input", "");
      checkbox.type = "checkbox";
      checkbox.checked = marked.includes(key);
      const order = node("span", "");
      order.className = "receipt-review-step";
      order.id = `receipt-review-order-${key}`;
      checkbox.setAttribute(
        "aria-describedby",
        `${instructions.id} ${order.id}`,
      );
      controls.push([key, order]);
      checkbox.addEventListener("change", () => {
        marked = checkbox.checked
          ? [...marked, key]
          : marked.filter((id) => id !== key);
        result.replaceChildren();
        feedback.textContent =
          "Selection updated. Replay to refresh the review.";
        sync();
      });
      field.append(checkbox, " ", label);
      group.append(field, order);
      choices.append(group);
    }
    if (!controls.length)
      choices.append(node("p", "No available evidence to mark."));
    replay.addEventListener("click", () => {
      if (!marked.length) return;
      result.replaceChildren(
        ...marked.map((key) => {
          const [, label, valueFor] = reviewFields.find(([id]) => id === key);
          const item = node("li", "");
          item.append(node("strong", label), ": ", valueFor(right));
          return item;
        }),
      );
      feedback.textContent = `${marked.length} review ${marked.length === 1 ? "step" : "steps"} replayed on Receipt B.`;
    });
    sync();
    section.append(
      node("h4", "Review path"),
      choices,
      replay,
      feedback,
      result,
    );
    return section;
  }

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
    const pair =
      left && right && left !== right
        ? JSON.stringify([source, selectorA.value, selectorB.value])
        : "";
    if (!pair || pair !== activePair) marked = [];
    activePair = pair;
    if (left) marked = marked.filter((key) => hasReviewField(left, key));
    reset.disabled = !left && !right;
    cards.replaceChildren();
    reviewPanel.replaceChildren();
    if (entries.size < 2) {
      recap.textContent = "Two recorded occurrences are needed to compare.";
    } else if (!left || !right || left === right) {
      recap.textContent = "Choose two different receipts from this schedule.";
    } else {
      recap.textContent = `Captured fingerprints: ${compareReceiptFingerprints(left, right)}.`;
      cards.append(card(left, "Receipt A"), card(right, "Receipt B"));
      reviewPanel.append(review(left, right));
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
  const coverageStatus = get("planning-coverage-status");
  const journal = get("planning-journal");
  const comparison = createReceiptComparison(get);
  const content = get("planning-content");
  let schedules = [];
  let generation = 0;
  let previous = "";
  let loaded = false;
  let comparisonSchedule = null;
  let clearStartProof = () => {};
  let link = null;
  let linkHash = null;
  const back = get("planning-back");

  function receiptUnavailable() {
    if (link) message.textContent = "Receipt unavailable.";
  }

  function setReceiptRoute(next) {
    const hash = next ? location.hash : null;
    if (hash === linkHash) return;
    generation++;
    clearStartProof();
    link = next;
    linkHash = hash;
    back.hidden = !link;
    loaded = false;
    content.hidden = true;
    projection.replaceChildren();
    renderCollisionCoverage(coverageStatus);
    journal.replaceChildren();
    comparison.update(null, []);
    comparisonSchedule = null;
    message.textContent = link?.scheduleId
      ? "Loading receipt…"
      : link
        ? "Receipt unavailable."
        : "Loading planning…";
  }
  window.addEventListener("hashchange", () => {
    clearStartProof();
    for (const section of journal.querySelectorAll(".receipt-passages"))
      section.dispatchEvent(new Event("reset-passages"));
  });

  async function getJson(path, acceptResponse) {
    const response = await api(path, { acceptResponse });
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
      preview.collision_coverage,
    );
    renderCollisionCoverage(coverageStatus, preview.collision_coverage);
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
      if (current()) {
        renderCollisionCoverage(coverageStatus);
        for (const mark of projection.querySelectorAll(".radar-coverage-mark"))
          mark.remove();
        message.textContent =
          "Could not refresh the projection. Showing the previous dates; select Refresh planning to retry.";
      }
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
    clearStartProof();
    const sequence = ++generation;
    loaded = false;
    const target = link;
    const hash = location.hash;
    const current = () => sequence === generation && location.hash === hash;
    const schedule = schedules.find(
      ({ id }) => id === (target ? target.scheduleId : select.value),
    );
    if (comparisonSchedule !== (schedule?.id ?? null)) {
      comparisonSchedule = schedule?.id ?? null;
      comparison.update(comparisonSchedule, []);
    }
    content.hidden = true;
    projection.replaceChildren();
    renderCollisionCoverage(coverageStatus);
    journal.replaceChildren();
    if (!schedule) {
      refresh.disabled = true;
      message.textContent = target
        ? "Receipt unavailable."
        : "Create a schedule to see its projected dates and recorded decisions.";
      return;
    }
    refresh.disabled = false;
    message.textContent = target ? "Loading receipt…" : "Loading planning…";
    const base = `/api/schedules/${encodeURIComponent(schedule.id)}`;
    try {
      const [preview, history] = await Promise.all([
        getJson(`${base}/preview?count=5`, current),
        getJson(`${base}/journal?limit=10`, current),
      ]);
      if (!current()) return;
      const match = target
        ? exactReceipt(target, schedule.id, history.entries)
        : null;
      if (target && !match) {
        receiptUnavailable();
        return;
      }
      showProjection(schedule, preview);
      const entries = match ? [match] : history.entries;
      get("planning-no-journal").hidden = Boolean(entries.length);
      comparison.update(schedule.id, match ? [] : entries);
      for (const entry of entries) {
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
        if (entry.decision === "enqueued" && entry.job_id) {
          const checkStart = node("button", "Check recorded start");
          checkStart.type = "button";
          checkStart.className = "text-button receipt-start-check";
          const startStatus = node("p", "");
          startStatus.className = "receipt-start-status";
          startStatus.setAttribute("role", "status");
          let request = 0;
          let busy = false;
          const reset = () => {
            request++;
            busy = false;
            startStatus.textContent = "";
            checkStart.removeAttribute("aria-disabled");
          };
          receipt.addEventListener("toggle", () => {
            if (!receipt.open) reset();
            else if (clearStartProof !== reset) clearStartProof();
          });
          checkStart.addEventListener("click", async () => {
            if (busy || !receipt.open || select.value !== schedule.id) return;
            if (clearStartProof !== reset) clearStartProof();
            clearStartProof = reset;
            busy = true;
            const attempt = ++request;
            const view = location.hash;
            const current = () =>
              attempt === request &&
              sequence === generation &&
              receipt.isConnected &&
              receipt.open &&
              select.value === schedule.id &&
              location.hash === view;
            checkStart.setAttribute("aria-disabled", "true");
            startStatus.textContent = "Checking the recorded start…";
            try {
              const proof = await api(
                `${base}/journal?start_for=${encodeURIComponent(entry.scheduled_for)}`,
                { acceptResponse: current, readScopedJson: true },
              );
              if (!current()) return;
              const start = proof?.started;
              startStatus.textContent =
                proof?.scheduled_for === entry.scheduled_for &&
                start?.job_id === entry.job_id &&
                Number.isSafeInteger(start.event_id) &&
                start.event_id > 0
                  ? `Start recorded · Event #${start.event_id}`
                  : "No unique start could be verified for this occurrence.";
            } catch {
              if (current())
                startStatus.textContent = "Could not check the recorded start.";
            } finally {
              if (current()) {
                busy = false;
                checkStart.removeAttribute("aria-disabled");
              }
            }
          });
          const startEvidence = node("dd", "");
          startEvidence.className = "receipt-start-evidence";
          startEvidence.append(checkStart, startStatus);
          row("Recorded start evidence", startEvidence);
        }
        row("Captured input revision · SHA-256", digest);
        receipt.append(summary, facts);
        if (
          entry.job_id &&
          Object.hasOwn(runStates, entry.receipt?.job_status)
        ) {
          const inspect = node("button", "View run timeline");
          inspect.type = "button";
          inspect.className = "text-button receipt-timeline-link";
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
            receipt,
            decision,
            openRun,
          }),
        );
        receipt.open = Boolean(match);
        if (!match) {
          const href = receiptHref(schedule.id, entry.scheduled_for);
          if (href) {
            const direct = node("a", "Open exact receipt");
            direct.href = href;
            direct.setAttribute(
              "aria-label",
              `Open exact receipt due ${entry.scheduled_for}`,
            );
            receipt.append(direct);
          }
        }
        item.append(receipt);
        journal.append(item);
      }
      content.hidden = false;
      loaded = true;
    } catch {
      if (current())
        message.textContent = target
          ? "Receipt unavailable."
          : "Planning unavailable. Select Refresh planning to retry.";
    }
  }

  select.addEventListener("change", () => {
    if (link) location.hash = "#schedules";
    else load();
  });
  refresh.addEventListener("click", load);
  return {
    setReceiptRoute,
    receiptUnavailable,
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
      if (link) select.value = link.scheduleId ?? "";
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
      clearStartProof();
      generation++;
      schedules = [];
      comparison.update(null, []);
      comparisonSchedule = null;
      previous = "";
      loaded = false;
      select.replaceChildren();
      select.disabled = true;
      refresh.disabled = true;
      content.hidden = true;
      projection.replaceChildren();
      renderCollisionCoverage(coverageStatus);
      journal.replaceChildren();
      message.textContent = link ? "Receipt unavailable." : "Loading planning…";
    },
  };
}

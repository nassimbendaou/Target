import {
  createPlanningView,
  renderCollisionCoverage,
  renderProjection,
} from "./planning-view.js";
import { renderScheduleComparison } from "./schedule-whatif.js";

const get = (id) => document.getElementById(id);
const dialog = get("schedule-editor");
const form = get("schedule-form");
const field = (name) => form.elements.namedItem(name);
const list = get("schedule-list");
const empty = get("schedule-empty");
const create = get("schedule-new");
const days = [
  "",
  "Monday",
  "Tuesday",
  "Wednesday",
  "Thursday",
  "Friday",
  "Saturday",
  "Sunday",
];
const ordinals = {
  1: "First",
  2: "Second",
  3: "Third",
  4: "Fourth",
  "-1": "Last",
};
const ordinalOrder = [1, 2, 3, 4, -1];
const maxMonthlySlots = 12;
const slotList = get("schedule-monthly-slots");
const addSlotButton = get("schedule-add-slot");

function monthlySlots(rule) {
  return (
    rule.slots ?? [
      { ordinal: rule.ordinal, weekday: rule.weekday, time: rule.time },
    ]
  );
}

function duplicateSlotIndex(slots) {
  const seen = new Set();
  return slots.findIndex((slot) => {
    const key = JSON.stringify(slot);
    if (seen.has(key)) return true;
    seen.add(key);
    return false;
  });
}

const outcomes = {
  launched: "Run created",
  busy: "Skipped: worker busy",
  missed: "Missed: see journal",
  maintenance: "Skipped: maintenance window",
};

function el(tag, value = "", css = "") {
  const node = document.createElement(tag);
  node.textContent = value;
  node.className = css;
  return node;
}

function notice(id, message, error = false, context = "") {
  const item = get(id);
  item.textContent = message;
  item.dataset.context = context;
  item.classList.toggle("error", error);
  item.hidden = !message;
}

function pattern(rule) {
  let daysLabel = "Every day";
  if (rule.frequency === "weekly")
    daysLabel = rule.weekdays.map((day) => days[day].slice(0, 3)).join(", ");
  else if (rule.frequency === "monthly_date")
    daysLabel = `Day ${rule.day} of each month`;
  else if (rule.frequency === "monthly_weekday") {
    const slots = monthlySlots(rule);
    const entries = slots.map(
      (slot) =>
        `${ordinals[slot.ordinal]} ${days[slot.weekday]} at ${slot.time}`,
    );
    if (slots.length === 1) {
      const [slot] = slots;
      return `${ordinals[slot.ordinal]} ${days[slot.weekday]} of each month at ${slot.time} · ${rule.timezone}`;
    }
    return `Monthly · ${entries.join("; ")} · ${rule.timezone}`;
  }
  return `${daysLabel} at ${rule.time} · ${rule.timezone}`;
}

function timestamp(value, zone) {
  let label = value;
  try {
    label = new Intl.DateTimeFormat(undefined, {
      timeZone: zone,
      dateStyle: "medium",
      timeStyle: "short",
    }).format(new Date(value));
  } catch {
    // The browser may not know a time zone available to the backend.
  }
  const time = el("time", label);
  time.dateTime = value;
  return time;
}

function button(label, name, onClick, css = "secondary-button") {
  const item = el("button", label, css);
  item.type = "button";
  if (name) item.setAttribute("aria-label", `${label}: ${name}`);
  item.addEventListener("click", onClick);
  return item;
}

export function createScheduleView({ api, canManage, getCatalog, openRun }) {
  let schedules = null;
  let generation = 0;
  let fetchTask;
  let selected;
  let pending = false;
  let confirming = false;
  const planning = createPlanningView({ api, openRun });
  let draftSequence = 0;

  const comparison = get("schedule-whatif");
  const radarStatus = get("schedule-preview-coverage");

  function clearComparison() {
    comparison.hidden = true;
    comparison.replaceChildren();
  }

  function resetPreview() {
    draftSequence++;
    clearComparison();
    renderCollisionCoverage(radarStatus);
    get("schedule-preview").disabled = pending;
    get("schedule-preview").textContent = selected
      ? "Preview changes"
      : "Preview dates";
    get("schedule-preview-dates").replaceChildren();
    get("schedule-preview-status").textContent = selected
      ? "Compare the draft with the saved schedule without saving."
      : "Preview the rule without saving.";
  }

  function rejectDuplicateDraftSlot(rule) {
    if (rule?.frequency !== "monthly_weekday") return false;
    const duplicate = duplicateSlotIndex(rule.slots);
    if (duplicate < 0) return false;
    notice(
      "schedule-editor-error",
      `Monthly time ${duplicate + 1} duplicates an earlier row. Change it or remove it.`,
      true,
      "duplicate-slot",
    );
    slotList.children[duplicate].querySelector('[data-slot="time"]').focus();
    return true;
  }

  async function previewDraft() {
    if (!canManage() || pending || !dialog.open || confirming) return;
    const sequence = ++draftSequence;
    const trigger = get("schedule-preview");
    const status = get("schedule-preview-status");
    const dates = get("schedule-preview-dates");
    const baseline = selected;
    clearComparison();
    renderCollisionCoverage(radarStatus);
    dates.replaceChildren();
    let data;
    try {
      data = definition();
    } catch (error) {
      status.textContent = error.message;
      trigger.disabled = false;
      return;
    }
    if (rejectDuplicateDraftSlot(data.rule)) {
      status.textContent = "Resolve the duplicate before previewing.";
      trigger.disabled = false;
      return;
    }
    const { rule, maintenance, enabled, template_id } = data;
    trigger.disabled = true;
    dates.replaceChildren();
    status.textContent = "Calculating projected dates…";
    try {
      const result = await persist("/api/schedules/preview", "POST", {
        rule,
        maintenance,
        enabled,
        ...(template_id ? { template_id } : {}),
        ...(baseline?.id
          ? { schedule_id: baseline.id, version: baseline.version }
          : {}),
        count: 5,
      });
      if (sequence !== draftSequence || !dialog.open || selected !== baseline)
        return;
      status.textContent = result.occurrences.length
        ? `Draft projection · ${rule.timezone} · Not saved`
        : "No dates found for this draft. Nothing was saved.";
      renderProjection(
        dates,
        result.occurrences,
        rule.timezone,
        result.maintenance_occurrences,
        result.collisions,
        result.collision_coverage,
      );
      renderCollisionCoverage(radarStatus, result.collision_coverage);
      if (baseline && result.comparison) {
        const summary = renderScheduleComparison(comparison, result.comparison);
        status.textContent = `${summary}. Draft not saved.`;
      }
    } catch (error) {
      if (sequence !== draftSequence || !dialog.open || selected !== baseline)
        return;
      clearComparison();
      renderCollisionCoverage(radarStatus);
      dates.replaceChildren();
      status.textContent =
        error.status === 409 || (baseline && error.status === 404)
          ? "Saved schedule changed or was removed. Copy any draft values you need, then reopen the schedule before comparing again."
          : `${error.message} Your draft is unchanged. Try previewing again.`;
    } finally {
      if (sequence === draftSequence) trigger.disabled = false;
    }
  }

  function readSlots() {
    return [...slotList.children].map((row) => ({
      ordinal: Number(row.querySelector('[data-slot="ordinal"]').value),
      weekday: Number(row.querySelector('[data-slot="weekday"]').value),
      time: row.querySelector('[data-slot="time"]').value,
    }));
  }

  function clearResolvedDuplicate() {
    const error = get("schedule-editor-error");
    if (
      error.dataset.context === "duplicate-slot" &&
      (field("frequency").value !== "monthly_weekday" ||
        duplicateSlotIndex(readSlots()) === -1)
    )
      notice("schedule-editor-error", "");
  }

  function updateSlotControls() {
    const rows = [...slotList.children];
    addSlotButton.disabled = pending || rows.length >= maxMonthlySlots;
    for (const [index, row] of rows.entries()) {
      const n = index + 1;
      row.querySelector("legend").textContent = `Monthly time ${n}`;
      for (const control of row.querySelectorAll("[data-slot-label]"))
        control.setAttribute(
          "aria-label",
          `${control.dataset.slotLabel} for monthly time ${n}`,
        );
      const remove = row.querySelector("button");
      remove.hidden = rows.length === 1;
      remove.disabled = pending;
      remove.setAttribute("aria-label", `Remove monthly time ${n}`);
    }
  }

  function slotField(row, key, label, value, options = null) {
    const wrapper = el("label");
    wrapper.append(el("span", label));
    const input = el(options ? "select" : "input");
    input.dataset.slot = key;
    input.dataset.slotLabel = label;
    if (options)
      input.replaceChildren(
        ...options.map(([id, name]) => new Option(name, String(id))),
      );
    else {
      input.type = "time";
      input.step = "60";
      input.required = true;
    }
    input.value = String(value);
    wrapper.append(input);
    row.append(wrapper);
  }

  function addSlot(slot, focus = false) {
    if (slotList.children.length >= maxMonthlySlots) return;
    const item = el("li");
    const row = el("fieldset", "", "schedule-slot");
    row.append(el("legend", "", "sr-only"));
    slotField(
      row,
      "ordinal",
      "Occurrence",
      slot.ordinal,
      ordinalOrder.map((id) => [id, ordinals[id]]),
    );
    slotField(
      row,
      "weekday",
      "Weekday",
      slot.weekday,
      days.slice(1).map((day, i) => [i + 1, day]),
    );
    slotField(row, "time", "Local time", slot.time);
    row.append(
      button(
        "Remove",
        "",
        () => {
          if (slotList.children.length <= 1 || pending) return;
          const nearby = item.nextElementSibling ?? item.previousElementSibling;
          item.remove();
          updateSlotControls();
          nearby?.querySelector("select").focus();
        },
        "text-button",
      ),
    );
    item.append(row);
    slotList.append(item);
    updateSlotControls();
    if (focus) item.querySelector("select").focus();
  }

  function anotherSlot() {
    const rows = readSlots();
    const last = rows.at(-1) || {
      ordinal: -1,
      weekday: 1,
      time: field("time").value,
    };
    const time = last.time || "09:00";
    const i = ordinalOrder.indexOf(last.ordinal) + 1;
    const choices = [...ordinalOrder.slice(i), ...ordinalOrder.slice(0, i)];
    const weekdays = [
      last.weekday,
      ...days
        .slice(1)
        .map((_, i) => i + 1)
        .filter((day) => day !== last.weekday),
    ];
    for (const weekday of weekdays) {
      for (const ordinal of choices) {
        if (
          !rows.some(
            (row) =>
              row.ordinal === ordinal &&
              row.weekday === weekday &&
              row.time === time,
          )
        ) {
          addSlot({ ordinal, weekday, time }, true);
          return;
        }
      }
    }
  }

  function availableTemplates() {
    return (
      getCatalog()?.templates.filter((template) => template.available) || []
    );
  }

  function updateControls() {
    create.hidden = !canManage();
    create.disabled = pending || !availableTemplates().length;
  }

  function row(schedule) {
    const item = el("li", "", "schedule-row");
    item.dataset.scheduleId = schedule.id;
    const state = schedule.pause_reason
      ? "Review required"
      : schedule.enabled
        ? "Enabled"
        : "Paused";
    const title = el("h3", schedule.name);
    title.dir = "auto";
    const badge = el("span", state, "schedule-state");
    badge.dataset.state = schedule.pause_reason
      ? "blocked"
      : schedule.enabled
        ? "enabled"
        : "paused";
    const details = el("div", "", "schedule-definition");
    const id = el("div", "", "schedule-identity");
    id.append(title, badge);
    const current = availableTemplates().find(
      ({ id }) => id === schedule.template_id,
    );
    details.append(
      id,
      el("p", current?.name || schedule.template_name),
      el("p", pattern(schedule.rule), "schedule-pattern"),
    );
    if (schedule.pause_reason)
      details.append(el("p", schedule.pause_reason, "schedule-blocked"));
    const next = el("div", "", "schedule-next");
    next.append(
      el("span", "Next occurrence", "schedule-label"),
      schedule.next_run_at
        ? timestamp(schedule.next_run_at, schedule.rule.timezone)
        : el("span", "Not scheduled"),
    );
    const last = el("div", "", "schedule-last");
    last.append(
      el("span", "Last occurrence", "schedule-label"),
      el("span", outcomes[schedule.last_status] || "No attempts yet"),
    );
    if (schedule.last_occurrence_at)
      last.append(
        timestamp(schedule.last_occurrence_at, schedule.rule.timezone),
      );
    if (schedule.last_job_id)
      last.append(
        button(
          "View run",
          schedule.name,
          async () => {
            if (!(await openRun(schedule.last_job_id)))
              notice(
                "schedule-notice",
                "This run is outside the latest 100 jobs.",
              );
          },
          "text-button",
        ),
      );
    item.append(details, next, last);

    if (canManage()) {
      const actions = el("div", "", "schedule-actions");
      actions.append(
        button(schedule.pause_reason ? "Review" : "Edit", schedule.name, () =>
          open(schedule),
        ),
      );
      if (!schedule.pause_reason)
        actions.append(
          button(
            schedule.enabled ? "Pause" : "Enable",
            schedule.name,
            (event) =>
              change(
                schedule,
                schedule.enabled ? "pause" : "resume",
                event.currentTarget,
              ),
            "text-button",
          ),
        );
      item.append(actions);
    }
    return item;
  }

  function draw() {
    updateControls();
    const focused = document.activeElement;
    const previousId =
      focused?.closest("[data-schedule-id]")?.dataset.scheduleId;
    const previousAction = focused?.getAttribute("aria-label");
    list.replaceChildren(...(schedules || []).map(row));
    empty.hidden = Boolean(schedules?.length);
    empty.textContent =
      schedules === null ? "Loading schedules…" : "No scheduled runs yet.";
    if (previousId && previousAction) {
      const replacement = [...list.querySelectorAll("button")].find(
        (item) =>
          item.closest("[data-schedule-id]").dataset.scheduleId ===
            previousId && item.getAttribute("aria-label") === previousAction,
      );
      replacement?.focus({ preventScroll: true });
    }
  }

  async function refresh({ quiet = false } = {}) {
    if (fetchTask) return fetchTask;
    const session = generation;
    fetchTask = (async () => {
      try {
        const response = await api("/api/schedules");
        if (!response.ok) throw new Error("Could not load schedules.");
        const result = await response.json();
        if (session !== generation) return;
        if (JSON.stringify(result.schedules) !== JSON.stringify(schedules)) {
          schedules = result.schedules;
          draw();
        }
        planning.update(schedules, !quiet);
      } catch (error) {
        if (session !== generation) return;
        if (!quiet) {
          planning.receiptUnavailable();
          if (schedules === null)
            empty.textContent =
              "Schedules unavailable. Select Refresh schedules to try again.";
          notice(
            "schedule-notice",
            schedules
              ? "Could not refresh schedules. Showing the last loaded list."
              : error.message,
            true,
          );
        }
        throw error;
      } finally {
        if (session === generation) fetchTask = null;
      }
    })();
    return fetchTask;
  }

  function showRules() {
    const frequency = field("frequency").value;
    clearResolvedDuplicate();
    if (frequency === "monthly_weekday" && !slotList.children.length)
      addSlot({ ordinal: 1, weekday: 1, time: field("time").value || "09:00" });
    for (const section of form.querySelectorAll("[data-rule]")) {
      const visible =
        section.dataset.rule === "single_time"
          ? frequency !== "monthly_weekday"
          : section.dataset.rule === frequency;
      section.hidden = !visible;
      for (const input of section.matches("label")
        ? section.querySelectorAll("input,select")
        : section.matches("fieldset")
          ? [section]
          : [])
        input.disabled = !visible;
    }
  }

  function templateInfo() {
    const template = availableTemplates().find(
      ({ id }) => id === field("template_id").value,
    );
    get("schedule-template-info").textContent = template
      ? `${template.inventory.name} / ${template.target_group} · ${template.target_hosts.join(", ")}`
      : "Choose an approved template. Archived templates cannot be scheduled.";
  }

  function showConfirm(show) {
    confirming = show;
    get("schedule-confirm").hidden = !show;
    get("schedule-draft-preview").hidden = show;
    get("schedule-fields-scroll").hidden = show;
    get("schedule-remove").hidden = !selected || show;
    get("schedule-save").hidden = show;
    if (show) get("schedule-keep").focus();
  }

  function open(schedule = null) {
    if (!canManage() || pending) return;
    selected = schedule;
    form.reset();
    slotList.replaceChildren();
    const templates = availableTemplates();
    field("template_id").replaceChildren(
      new Option("Choose a template…", ""),
      ...templates.map(({ name, id }) => new Option(name, id)),
    );
    if (schedule) {
      field("name").value = schedule.name;
      field("template_id").value = templates.some(
        ({ id }) => id === schedule.template_id,
      )
        ? schedule.template_id
        : "";
      for (const key of ["frequency", "time", "timezone", "day"])
        if (schedule.rule[key] !== undefined)
          field(key).value = schedule.rule[key];
      if (schedule.rule.frequency === "monthly_weekday")
        for (const slot of monthlySlots(schedule.rule)) addSlot(slot);
      for (const item of form.querySelectorAll('[name="weekday_choice"]'))
        item.checked =
          schedule.rule.weekdays?.includes(Number(item.value)) ?? false;
      field("enabled").checked = schedule.enabled;
      if (schedule.maintenance) {
        field("maintenance_start").value = new Date(
          schedule.maintenance.starts_at,
        )
          .toISOString()
          .slice(0, 19);
        field("maintenance_end").value = new Date(schedule.maintenance.ends_at)
          .toISOString()
          .slice(0, 19);
      }
    } else {
      form.querySelector('[name="weekday_choice"][value="1"]').checked = true;
    }
    get("schedule-editor-title").textContent = schedule?.pause_reason
      ? "Review schedule"
      : schedule
        ? "Edit schedule"
        : "Create schedule";
    get("schedule-editor-intro").textContent =
      schedule?.pause_reason ||
      "Choose an approved template and its recurring time.";
    notice("schedule-editor-error", "");
    templateInfo();
    showRules();
    showConfirm(false);
    resetPreview();
    dialog.showModal();
    field("name").focus();
  }

  function maintenanceWindow() {
    const start = field("maintenance_start").value;
    const end = field("maintenance_end").value;
    if (!start && !end) return null;
    if (!start || !end)
      throw new Error("Enter both UTC maintenance times, or clear the window.");
    const starts = new Date(`${start}Z`);
    const ends = new Date(`${end}Z`);
    if (
      Number.isNaN(starts.getTime()) ||
      Number.isNaN(ends.getTime()) ||
      ends <= starts
    )
      throw new Error("Maintenance must end after it starts (UTC).");
    return { starts_at: starts.toISOString(), ends_at: ends.toISOString() };
  }

  function definition() {
    const rule = {
      frequency: field("frequency").value,
      timezone: field("timezone").value,
    };
    if (rule.frequency === "monthly_weekday") rule.slots = readSlots();
    else rule.time = field("time").value;
    if (rule.frequency === "weekly")
      rule.weekdays = [
        ...form.querySelectorAll('[name="weekday_choice"]:checked'),
      ].map((item) => Number(item.value));
    if (rule.frequency === "monthly_date")
      rule.day = Number(field("day").value);
    return {
      name: field("name").value,
      template_id: field("template_id").value,
      enabled: field("enabled").checked,
      maintenance: maintenanceWindow(),
      rule,
    };
  }

  async function persist(path, method, data) {
    const response = await api(path, {
      method,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    });
    const result = await response.json();
    if (!response.ok) {
      const error = new Error(result.error || "Could not update the schedule.");
      error.status = response.status;
      throw error;
    }
    return result;
  }

  async function afterChange(message, id) {
    // Ignore any read that began before the mutation, then request current data.
    if (fetchTask) await fetchTask.catch(() => {});
    try {
      await refresh();
      notice("schedule-notice", message);
      const target = [
        ...list.querySelectorAll(".schedule-actions button"),
      ].find(
        (item) => item.closest("[data-schedule-id]").dataset.scheduleId === id,
      );
      (target || get("schedule-board-title")).focus();
    } catch {
      notice(
        "schedule-notice",
        "Change saved. Refresh schedules to update this list.",
        true,
      );
    }
  }

  async function edit(remove = false) {
    if (!canManage() || pending) return;
    const session = generation;
    const id = selected?.id;
    let data;
    try {
      data = remove ? { version: selected.version } : definition();
    } catch (error) {
      notice("schedule-editor-error", error.message, true);
      (!field("maintenance_start").value
        ? field("maintenance_start")
        : field("maintenance_end")
      ).focus();
      return;
    }
    if (id && !remove) data.version = selected.version;
    if (data.rule?.frequency === "weekly" && !data.rule.weekdays.length) {
      notice("schedule-editor-error", "Choose at least one weekday.", true);
      form.querySelector('[name="weekday_choice"]').focus();
      return;
    }
    if (rejectDuplicateDraftSlot(data.rule)) return;
    pending = true;
    updateControls();
    notice("schedule-editor-error", "");
    for (const item of form.querySelectorAll("button, #schedule-editor-fields"))
      item.disabled = true;
    try {
      const path = id ? `/api/schedules/${id}` : "/api/schedules";
      const result = await persist(
        remove ? `${path}/remove` : path,
        id && !remove ? "PUT" : "POST",
        data,
      );
      if (session !== generation) return;
      dialog.close();
      await afterChange(
        remove
          ? "Schedule removed. Occurrence history removed; queued jobs and past runs were kept."
          : id
            ? "Schedule updated."
            : "Schedule created.",
        result.id,
      );
    } catch (error) {
      if (session === generation)
        notice("schedule-editor-error", error.message, true);
    } finally {
      if (session === generation) releaseEditor();
    }
  }

  function releaseEditor() {
    pending = false;
    for (const item of form.querySelectorAll("button, #schedule-editor-fields"))
      item.disabled = false;
    updateSlotControls();
    updateControls();
  }

  async function change(schedule, operation, trigger) {
    if (!canManage()) return;
    const session = generation;
    trigger.disabled = true;
    try {
      await persist(`/api/schedules/${schedule.id}/${operation}`, "POST", {
        version: schedule.version,
      });
      if (session === generation)
        await afterChange(
          operation === "pause" ? "Schedule paused." : "Schedule enabled.",
          schedule.id,
        );
    } catch (error) {
      if (session === generation)
        notice("schedule-notice", error.message, true);
    } finally {
      trigger.disabled = false;
    }
  }

  get("schedule-clear-maintenance").addEventListener("click", () => {
    field("maintenance_start").value = "";
    field("maintenance_end").value = "";
    resetPreview();
    field("maintenance_start").focus();
  });
  get("schedule-preview").addEventListener("click", previewDraft);
  form.addEventListener("input", resetPreview);
  form.addEventListener("change", resetPreview);
  slotList.addEventListener("click", (event) => {
    if (event.target.closest("button")) resetPreview();
  });
  addSlotButton.addEventListener("click", resetPreview);
  dialog.addEventListener("close", resetPreview);
  create.addEventListener("click", () => open());
  addSlotButton.addEventListener("click", anotherSlot);
  slotList.addEventListener("input", clearResolvedDuplicate);
  slotList.addEventListener("change", clearResolvedDuplicate);
  field("frequency").addEventListener("change", showRules);
  field("template_id").addEventListener("change", templateInfo);
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    if (!confirming) edit();
  });
  get("schedule-remove").addEventListener("click", () => showConfirm(true));
  get("schedule-keep").addEventListener("click", () => {
    showConfirm(false);
    get("schedule-remove").focus();
  });
  get("schedule-confirm-remove").addEventListener("click", () => edit(true));
  get("schedule-cancel").addEventListener("click", () => dialog.close());
  dialog.addEventListener("cancel", (event) => {
    if (pending) event.preventDefault();
  });
  get("schedule-refresh").addEventListener("click", async (event) => {
    const trigger = event.currentTarget;
    trigger.disabled = true;
    notice("schedule-notice", "");
    try {
      await refresh();
    } catch {
      // The view already reports the read error.
    } finally {
      trigger.disabled = false;
    }
  });

  return {
    refresh,
    setReceiptRoute: planning.setReceiptRoute,
    updateCatalog: draw,
    clear() {
      generation++;
      resetPreview();
      planning.clear();
      schedules = null;
      fetchTask = null;
      selected = null;
      form.reset();
      slotList.replaceChildren();
      if (dialog.open) dialog.close();
      field("template_id").replaceChildren();
      get("schedule-template-info").textContent = "";
      releaseEditor();
      notice("schedule-notice", "");
      notice("schedule-editor-error", "");
      draw();
    },
  };
}

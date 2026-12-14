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
const outcomes = {
  launched: "Run created",
  busy: "Skipped: worker busy",
  missed: "Missed: Target offline or late",
};

function el(tag, value = "", css = "") {
  const node = document.createElement(tag);
  node.textContent = value;
  node.className = css;
  return node;
}

function notice(id, message, error = false) {
  const item = get(id);
  item.textContent = message;
  item.classList.toggle("error", error);
  item.hidden = !message;
}

function pattern(rule) {
  let daysLabel = "Every day";
  if (rule.frequency === "weekly")
    daysLabel = rule.weekdays.map((day) => days[day].slice(0, 3)).join(", ");
  else if (rule.frequency === "monthly_date")
    daysLabel = `Day ${rule.day} of each month`;
  else if (rule.frequency === "monthly_weekday")
    daysLabel = `${ordinals[rule.ordinal]} ${days[rule.weekday]} of each month`;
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
      } catch (error) {
        if (session !== generation) return;
        if (!quiet) {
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
    for (const section of form.querySelectorAll("[data-rule]")) {
      const visible = section.dataset.rule === field("frequency").value;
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
    get("schedule-editor-fields").hidden = show;
    get("schedule-remove").hidden = !selected || show;
    get("schedule-save").hidden = show;
    if (show) get("schedule-keep").focus();
  }

  function open(schedule = null) {
    if (!canManage() || pending) return;
    selected = schedule;
    form.reset();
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
      for (const key of [
        "frequency",
        "time",
        "timezone",
        "day",
        "ordinal",
        "weekday",
      ])
        if (schedule.rule[key] !== undefined)
          field(key).value = schedule.rule[key];
      for (const item of form.querySelectorAll('[name="weekday_choice"]'))
        item.checked =
          schedule.rule.weekdays?.includes(Number(item.value)) ?? false;
      field("enabled").checked = schedule.enabled;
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
    dialog.showModal();
    field("name").focus();
  }

  function definition() {
    const rule = Object.fromEntries(
      ["frequency", "time", "timezone"].map((key) => [key, field(key).value]),
    );
    if (rule.frequency === "weekly")
      rule.weekdays = [
        ...form.querySelectorAll('[name="weekday_choice"]:checked'),
      ].map((item) => Number(item.value));
    if (rule.frequency === "monthly_date")
      rule.day = Number(field("day").value);
    if (rule.frequency === "monthly_weekday") {
      rule.ordinal = Number(field("ordinal").value);
      rule.weekday = Number(field("weekday").value);
    }
    return {
      name: field("name").value,
      template_id: field("template_id").value,
      enabled: field("enabled").checked,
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
    if (!response.ok)
      throw new Error(result.error || "Could not update the schedule.");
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
    const data = remove ? { version: selected.version } : definition();
    if (id && !remove) data.version = selected.version;
    if (data.rule?.frequency === "weekly" && !data.rule.weekdays.length) {
      notice("schedule-editor-error", "Choose at least one weekday.", true);
      form.querySelector('[name="weekday_choice"]').focus();
      return;
    }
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
          ? "Schedule removed. Run history was kept."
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

  create.addEventListener("click", () => open());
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
    updateCatalog: draw,
    clear() {
      generation++;
      schedules = null;
      fetchTask = null;
      selected = null;
      form.reset();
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

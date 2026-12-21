import { replaceTemplateOptions } from "./template-options.js";
import { parseReceiptLink } from "./receipt-link.js";
import { compareFrom, updateComparison } from "./compare-view.js";
import { renderInventory } from "./inventory.js";
import { createTemplateView } from "./template-view.js";
import { createTriageView } from "./triage-view.js";
import { createScheduleView } from "./schedule-view.js";

const elements = {
  launch: document.querySelector("#launch-button"),
  launchLabel: document.querySelector("#launch-label"),
  launchTemplate: document.querySelector("#launch-template"),
  refresh: document.querySelector("#refresh-button"),
  search: document.querySelector("#search"),
  filter: document.querySelector("#status-filter"),
  groupFilter: document.querySelector("#group-filter"),
  templateFilter: document.querySelector("#template-filter"),
  notice: document.querySelector("#notice"),
  historyNotice: document.querySelector("#history-notice"),
  body: document.querySelector("#jobs-body"),
  empty: document.querySelector("#empty-state"),
  detailEmpty: document.querySelector("#detail-empty"),
  detailContent: document.querySelector("#detail-content"),
  detailActions: document.querySelector("#detail-actions"),
  cancel: document.querySelector("#cancel-button"),
  output: document.querySelector("#detail-output"),
  outputState: document.querySelector("#output-state"),
};

let jobs = [];
let selectedId = null;
let selectionMode = "implicit";
let displayedId = null;
let catalog = null;
let launchPending = false;
let cancelPending = false;
let session = null;
let historyState = "loading";
let hasHistorySnapshot = false;
let historyRequest = 0;
let loadingHistory = false;
let inspectOnReturn = null;

function selectRun(id) {
  selectedId = id;
  selectionMode = "explicit";
}

function updateSession(value) {
  session = value;
  document.querySelector("#signin-panel").hidden = Boolean(session);
  document.querySelector("#logout-button").hidden = !session;
  document.querySelector("#session-user").textContent = session
    ? [...new Set([session.user.name, ...session.user.roles])].join(" · ")
    : "Signed out";
  if (!session) {
    historyRequest++;
    launchPending = false;
    cancelPending = false;
    showNotice("");
    showNotice("", false, elements.historyNotice);
    loadingHistory = false;
    inspectOnReturn = null;
    historyState = "signed-out";
    hasHistorySnapshot = false;
    jobs = [];
    updateComparison(jobs, historyState);
    triageView.render(jobs, historyState, hasHistorySnapshot);
    for (const field of elements.detailContent.querySelectorAll(
      "dd, #detail-name, #detail-status, #run-timeline, #detail-output",
    )) {
      field.replaceChildren();
    }
    displayedId = null;
    catalog = null;
    templateView.clear();
    schedulesView.clear();
    elements.launchTemplate.replaceChildren(
      new Option("Loading templates…", ""),
    );
    updateFilters();
    selectedId = null;
    selectionMode = "implicit";
  }
  showView();
  render();
}

async function api(url, options = {}) {
  const { acceptResponse, readScopedJson, ...fetchOptions } = options;
  const requestSession = session;
  const response = await fetch(url, {
    ...fetchOptions,
    headers: { "X-CSRF-Token": session?.csrf || "", ...options.headers },
    cache: "no-store",
  });
  const assertCurrent = () => {
    if (acceptResponse && (session !== requestSession || !acceptResponse())) {
      throw new Error("Request context changed.");
    }
  };
  assertCurrent();
  if (response.status === 401) {
    updateSession(null);
    throw new Error("Session expired. Sign in again.");
  }
  if (!readScopedJson) return response;
  if (!response.ok) throw new Error("Could not check the recorded start.");
  const data = await response.json();
  assertCurrent();
  return data;
}

function showView(focus = false) {
  const receiptLink = parseReceiptLink(location.hash);
  const name = receiptLink ? "schedules" : location.hash.slice(1);
  document.querySelector("#receipt-signin-status").hidden =
    !receiptLink || Boolean(session);
  schedulesView.setReceiptRoute(receiptLink);
  const view = [
    "jobs",
    "triage",
    "compare",
    "templates",
    "schedules",
    "inventory",
  ].includes(name)
    ? name
    : "jobs";
  const label = view[0].toUpperCase() + view.slice(1);
  for (const section of document.querySelectorAll("main > section"))
    section.hidden = !session || section.id !== `${view}-view`;
  for (const link of document.querySelectorAll("[data-view]")) {
    const current = link.dataset.view === view;
    link.classList.toggle("current", current);
    if (current) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  document.querySelector("#current-section").textContent = label;
  document.title = `${label} · Target`;
  if (view === "compare" && session) updateComparison(jobs, historyState);
  if (view === "triage" && session)
    triageView.render(jobs, historyState, hasHistorySnapshot);
  if (view === "schedules" && session) schedulesView.refresh().catch(() => {});
  if (focus && session) {
    if (view === "jobs" && inspectOnReturn) {
      focusInspector(inspectOnReturn);
    } else document.querySelector(`#${view}-view h1`).focus();
    inspectOnReturn = null;
  }
}

function replaceOptions(select, label, options) {
  const prior = select.value;
  select.replaceChildren(
    new Option(label, ""),
    ...[...options]
      .sort((a, b) => a[1].localeCompare(b[1]))
      .map(([value, text]) => new Option(text, value)),
  );
  if (options.has(prior)) select.value = prior;
}

function updateFilters() {
  // Jobs arrive newest-first. Later map entries win, so an archived
  // template keeps its most recent historical name in the picker.
  const history = [...jobs].reverse().map((job) => job.template);
  const known = [...history, ...(catalog?.templates || [])];
  replaceOptions(
    elements.groupFilter,
    "All workflow groups",
    new Map(known.map(({ group }) => [group, group])),
  );
  replaceOptions(
    elements.templateFilter,
    "All templates",
    new Map(known.map(({ id, name }) => [id, name])),
  );
}

async function loadCatalog() {
  const identity = session;
  const response = await api("/api/catalog");
  if (!response.ok) throw new Error(`Server returned ${response.status}`);
  const result = await response.json();
  if (identity !== session) return;
  const firstCatalog = catalog === null;
  catalog = result;
  const templateOptions = catalog.templates.filter(
    (template) => template.available,
  );
  const selected = firstCatalog
    ? templateOptions[0]?.id
    : elements.launchTemplate.value;
  replaceTemplateOptions(elements.launchTemplate, templateOptions, selected);
  updateFilters();
  templateView.render(catalog);
  schedulesView.updateCatalog();
  renderInventory(catalog.inventories[0]);
  render();
}

function date(value) {
  return value
    ? new Date(value).toLocaleString(undefined, {
        dateStyle: "medium",
        timeStyle: "short",
      })
    : "—";
}

function duration(job) {
  if (!job.started_at) return "—";
  if (!job.finished_at) return "Running";
  const seconds = Math.max(
    0,
    Math.round((new Date(job.finished_at) - new Date(job.started_at)) / 1000),
  );
  return seconds < 60
    ? `${seconds}s`
    : `${Math.floor(seconds / 60)}m ${seconds % 60}s`;
}

function statusPill(status) {
  const pill = document.createElement("span");
  pill.className = `status-pill status-${status}`;
  pill.textContent = status.replace("_", " ");
  return pill;
}

function showNotice(message, error = false, target = elements.notice) {
  if (target.textContent !== message) target.textContent = message;
  target.classList.toggle("error", error);
  if (target.hidden !== !message) target.hidden = !message;
}

function focusInspector(target = "detail") {
  const anchors = {
    detail: "#detail-heading",
    output: "#output-heading",
    timeline: "#timeline-heading",
  };
  if (typeof target === "object") {
    const row = [
      ...document.querySelectorAll("#run-timeline [data-event-id]"),
    ].find((element) => element.dataset.eventId === String(target.eventId));
    if (row) {
      document.querySelector("#timeline-heading").parentElement.open = true;
      row.focus({ preventScroll: true });
      row.scrollIntoView({ block: "nearest" });
      return;
    }
    target = "timeline";
  }
  const title = document.querySelector(anchors[target]);
  if (target === "output")
    elements.output.scrollTop = elements.output.scrollHeight;
  if (target === "timeline") title.parentElement.open = true;
  title.focus({ preventScroll: true });
  title.scrollIntoView({ block: "start" });
}

function renderDetails() {
  const job = jobs.find((item) => item.id === selectedId);
  document.querySelector("#compare-selected").hidden =
    !job || ["queued", "running", "cancelling"].includes(job.status);
  elements.detailEmpty.hidden = Boolean(job);
  elements.detailContent.hidden = !job;
  const emptyMessage =
    selectionMode === "missing"
      ? "The selected run is no longer in recent history. Select a run to inspect its output."
      : "Select a run to inspect its output.";
  if (elements.detailEmpty.textContent.trim() !== emptyMessage)
    elements.detailEmpty.textContent = emptyMessage;
  if (!job) return;

  const eventLabels = {
    queued: "Run queued",
    started: "Execution started",
    cancellation_requested: "Cancellation requested",
    cancelled: "Run cancelled",
    succeeded: "Run succeeded",
    failed: "Run failed",
    timed_out: "Execution timed out",
    interrupted: "Run interruption recorded",
  };
  const events = job.events || [];
  document.querySelector("#timeline-empty").hidden = events.length > 0;
  document.querySelector("#run-timeline").replaceChildren(
    ...events.map((event) => {
      const item = document.createElement("li");
      if (Number.isSafeInteger(event.id)) {
        item.dataset.eventId = String(event.id);
        item.tabIndex = -1;
      }
      const label = document.createElement("span");
      label.textContent = eventLabels[event.event] || event.event;
      const time = document.createElement("time");
      time.dateTime = event.occurred_at;
      time.textContent = new Date(event.occurred_at).toLocaleString();
      item.append(label, time);
      if (event.actor) {
        const actor = document.createElement("span");
        actor.className = "event-actor";
        actor.textContent =
          event.actor.kind === "system"
            ? `Local scheduler · ${event.actor.schedule_name} · Scheduled for ${date(event.actor.scheduled_for)}`
            : `By ${event.actor.name} · ${event.actor.sub}`;
        item.append(actor);
      }
      return item;
    }),
  );
  document.querySelector("#detail-name").textContent = job.template.name;
  const hashes = job.template.source_hashes;
  document.querySelector("#input-legacy").hidden = Boolean(hashes);
  document.querySelector("#input-provenance").hidden = !hashes;
  document.querySelector("#detail-revision").textContent =
    job.template.revision || "";
  for (const [name, id] of [
    ["playbook.yml", "detail-playbook-hash"],
    ["inventory.yml", "detail-inventory-hash"],
    ["ansible.cfg", "detail-config-hash"],
  ])
    document.getElementById(id).textContent = hashes?.[name] || "";
  document.querySelector("#detail-group").textContent = job.template.group;
  document.querySelector("#detail-inventory").textContent =
    job.template.inventory.name;
  document.querySelector("#detail-target").textContent =
    job.template.target_group;
  document.querySelector("#detail-hosts").textContent =
    job.template.target_hosts.join(", ");
  document.querySelector("#detail-status").replaceWith(statusPill(job.status));
  document.querySelector(".detail-title .status-pill").id = "detail-status";
  document.querySelector("#detail-id").textContent = job.id;
  document.querySelector("#detail-created").textContent = date(job.created_at);
  document.querySelector("#detail-finished").textContent = date(
    job.finished_at,
  );
  document.querySelector("#detail-exit").textContent =
    job.return_code === null ? "—" : String(job.return_code);
  const active = ["queued", "running", "cancelling"].includes(job.status);
  elements.outputState.textContent = active
    ? "Live · updates every 2s"
    : "stdout + stderr";
  const followOutput =
    displayedId !== job.id ||
    elements.output.scrollTop + elements.output.clientHeight >=
      elements.output.scrollHeight - 8;
  const scrollTop = elements.output.scrollTop;
  const output =
    job.output ||
    (active ? "Waiting for Ansible output…" : "No output recorded.");
  if (elements.output.textContent !== output) {
    elements.output.textContent = output;
  }
  elements.output.scrollTop = followOutput
    ? elements.output.scrollHeight
    : scrollTop;
  displayedId = job.id;
  elements.detailActions.hidden =
    !session?.can_operate || !["queued", "running"].includes(job.status);
  elements.cancel.disabled = cancelPending;
}

function matchesJobFilters(job) {
  const query = elements.search.value.trim().toLowerCase();
  const status = elements.filter.value;
  const group = elements.groupFilter.value;
  const template = elements.templateFilter.value;
  return (
    (status === "all" || job.status === status) &&
    (!group || job.template.group === group) &&
    (!template || job.template.id === template) &&
    (!query ||
      job.id.toLowerCase().includes(query) ||
      job.status.includes(query) ||
      `${job.template.name} ${job.template.group} ${job.template.inventory.name} ${job.template.target_group} ${job.template.target_hosts.join(" ")}`
        .toLowerCase()
        .includes(query))
  );
}

function render() {
  const active = jobs.some((job) =>
    ["queued", "running", "cancelling"].includes(job.status),
  );
  elements.launchTemplate.disabled =
    active || launchPending || !catalog || !session?.can_operate;
  updateLaunchSelection();
  for (const button of document.querySelectorAll("[data-template-run]"))
    button.disabled =
      elements.launchTemplate.disabled || button.dataset.unavailable === "true";
  elements.launchLabel.textContent = active
    ? "Run in progress"
    : launchPending
      ? "Launching…"
      : "Run template";
  const counts = {
    total: jobs.length,
    succeeded: jobs.filter(({ status }) => status === "succeeded").length,
    failed: jobs.filter(
      ({ status }) => status === "failed" || status === "timed_out",
    ).length,
    active: jobs.filter(({ status }) =>
      ["queued", "running", "cancelling"].includes(status),
    ).length,
  };
  const hasHistory = historyState === "ready" || jobs.length > 0;
  for (const [metric, count] of Object.entries(counts)) {
    document.querySelector("#metric-" + metric).textContent = hasHistory
      ? count
      : historyState === "error"
        ? "–"
        : "…";
  }

  const visible = jobs.filter(matchesJobFilters);
  elements.body.replaceChildren(
    ...visible.map((job) => {
      const row = document.createElement("tr");
      if (job.id === selectedId) row.className = "selected";
      const name = document.createElement("td");
      const button = document.createElement("button");
      button.className = "run-link";
      button.type = "button";
      button.textContent = job.template.name;
      button.setAttribute(
        "aria-label",
        `Inspect ${job.template.name} run ${job.id}`,
      );
      button.addEventListener("click", () => {
        selectRun(job.id);
        render();
        focusInspector();
      });
      const shortId = document.createElement("span");
      shortId.className = "run-id";
      shortId.textContent = `${job.template.group} · ${job.id.slice(0, 8)}`;
      name.append(button, shortId);
      const state = document.createElement("td");
      state.append(statusPill(job.status));
      const started = document.createElement("td");
      started.textContent = job.started_at
        ? date(job.started_at)
        : "Start not recorded";
      const elapsed = document.createElement("td");
      elapsed.textContent = duration(job);
      row.append(name, state, started, elapsed);
      return row;
    }),
  );
  elements.empty.hidden = visible.length > 0;
  const empty =
    historyState === "loading"
      ? ["Loading recent runs", "Fetching the available run history."]
      : historyState === "error"
        ? ["Run history unavailable", "Use Refresh to try again."]
        : jobs.length
          ? ["No matching runs", "Try another search or filter."]
          : [
              "No runs yet",
              "Run a template to see its status and Ansible output here.",
            ];
  elements.empty.dataset.state = historyState;
  for (const [selector, value] of [
    ["h3", empty[0]],
    ["p", empty[1]],
  ]) {
    const field = elements.empty.querySelector(selector);
    if (field.textContent !== value) field.textContent = value;
  }
  renderDetails();
  if (location.hash === "#compare" && session)
    updateComparison(jobs, historyState);
  if (location.hash === "#triage" && session)
    triageView.render(jobs, historyState, hasHistorySnapshot);
}

async function loadJobs(acceptResponse) {
  const request = ++historyRequest;
  const current = () =>
    request === historyRequest &&
    Boolean(session) &&
    (!acceptResponse || acceptResponse());
  loadingHistory = true;
  if (!acceptResponse && !jobs.length && historyState !== "ready") {
    historyState = "loading";
    render();
  }
  try {
    const response = await api(
      "/api/jobs",
      acceptResponse ? { acceptResponse: current } : undefined,
    );
    if (!response.ok) throw new Error(`Server returned ${response.status}`);
    const history = await response.json();
    if (!current()) return;
    historyState = "ready";
    hasHistorySnapshot = true;
    jobs = history;
    updateFilters();
    if (selectedId && !jobs.some((job) => job.id === selectedId)) {
      selectedId = null;
      if (selectionMode === "explicit") selectionMode = "missing";
    }
    if (selectionMode === "implicit" && !selectedId && jobs.length)
      selectedId = jobs[0].id;
    showNotice("", false, elements.historyNotice);
    render();
  } catch (error) {
    if (!current()) return;
    historyState = "error";
    updateComparison([], historyState);
    triageView.render(jobs, historyState, hasHistorySnapshot);
    if (location.hash !== "#triage")
      showNotice(
        `Could not load jobs. ${error.message}`,
        true,
        elements.historyNotice,
      );
    render();
  } finally {
    if (request === historyRequest) loadingHistory = false;
  }
}

function updateLaunchSelection() {
  elements.launch.disabled =
    elements.launchTemplate.disabled || !elements.launchTemplate.value;
}

async function launch(templateId) {
  if (
    !session ||
    launchPending ||
    !catalog?.templates.some(
      (template) => template.id === templateId && template.available,
    )
  )
    return;
  const actionSession = session;
  launchPending = true;
  showNotice("");
  elements.launchTemplate.value = templateId;
  location.hash = "jobs";
  render();
  try {
    const response = await api("/api/jobs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ template_id: templateId }),
    });
    const result = await response.json();
    if (!response.ok)
      throw new Error(result.error || `Server returned ${response.status}`);
    if (session !== actionSession) return;
    selectRun(result.id);
    await loadJobs();
  } catch (error) {
    if (session === actionSession)
      showNotice(`Could not launch job. ${error.message}`, true);
  } finally {
    if (session === actionSession) {
      launchPending = false;
      render();
    }
  }
}
elements.launchTemplate.addEventListener("change", updateLaunchSelection);
elements.launch.addEventListener("click", () =>
  launch(elements.launchTemplate.value),
);
elements.cancel.addEventListener("click", async () => {
  const jobId = selectedId;
  if (!jobId || !session || cancelPending) return;
  const actionSession = session;
  cancelPending = true;
  showNotice("");
  render();
  try {
    const response = await api(`/api/jobs/${jobId}/cancel`, {
      method: "POST",
    });
    const result = await response.json();
    if (!response.ok)
      throw new Error(result.error || `Server returned ${response.status}`);
    if (session !== actionSession) return;
    showNotice(`Cancellation requested for job ${jobId}.`);
    await loadJobs();
  } catch (error) {
    if (session === actionSession)
      showNotice(`Could not cancel job ${jobId}. ${error.message}`, true);
  } finally {
    if (session === actionSession) {
      cancelPending = false;
      render();
    }
  }
});
function refreshHistory() {
  return catalog ? loadJobs() : initialize();
}
elements.refresh.addEventListener("click", refreshHistory);
document
  .querySelector("#refresh-comparison")
  .addEventListener("click", refreshHistory);
document
  .querySelector("#compare-selected")
  .addEventListener("click", () => compareFrom(selectedId));
for (const side of ["baseline", "candidate"]) {
  document.querySelector(`#inspect-${side}`).addEventListener("click", () => {
    selectRun(document.querySelector(`#${side}-run`).value);
    inspectOnReturn = "detail";
    location.hash = "jobs";
    render();
  });
}
elements.search.addEventListener("input", render);
elements.filter.addEventListener("change", render);
elements.groupFilter.addEventListener("change", render);
elements.templateFilter.addEventListener("change", render);

async function initialize() {
  try {
    const identity = await fetch("/api/auth/session", { cache: "no-store" });
    if (identity.status === 401) {
      updateSession(null);
      return;
    }
    if (!identity.ok) throw new Error(`Server returned ${identity.status}`);
    updateSession(await identity.json());
    await loadCatalog();
    await loadJobs();
  } catch (error) {
    if (session) {
      templateView.failed(error.message);
      historyState = "error";
      render();
      updateComparison([], historyState);
      triageView.render(jobs, historyState, hasHistorySnapshot);
    }
    showNotice(
      `Could not load workflows and inventory. ${error.message}`,
      true,
    );
  }
}

document.querySelector("#logout-button").addEventListener("click", async () => {
  try {
    const response = await api("/api/auth/logout", { method: "POST" });
    if (!response.ok) throw new Error("Could not sign out");
    location.reload();
  } catch (error) {
    showNotice(error.message, true);
  }
});

function inspectFromTriage(jobId, target) {
  const job = jobs.find(({ id }) => id === jobId);
  if (!job) return;
  if (!matchesJobFilters(job)) {
    elements.search.value = "";
    elements.filter.value = "all";
    elements.groupFilter.value = "";
    elements.templateFilter.value = "";
  }
  selectRun(jobId);
  inspectOnReturn = target;
  location.hash = "jobs";
  render();
}

const triageView = createTriageView({
  inspect: inspectFromTriage,
  compare: compareFrom,
  refresh: refreshHistory,
});

const schedulesView = createScheduleView({
  api,
  canManage: () => Boolean(session?.can_manage_schedules),
  getCatalog: () => catalog,
  openRun: async (id, eventId, acceptResponse) => {
    const actionSession = session;
    const current = () =>
      Boolean(session) &&
      session === actionSession &&
      (!acceptResponse || acceptResponse());
    if (!current()) return false;
    if (!jobs.some((job) => job.id === id))
      await loadJobs(acceptResponse ? current : undefined);
    if (!current()) return false;
    const job = jobs.find((item) => item.id === id);
    if (!job || (eventId && !job.events?.some((event) => event.id === eventId)))
      return false;
    inspectFromTriage(id, eventId ? { eventId } : "timeline");
    return true;
  },
});

const templateView = createTemplateView({
  api,
  canManage: () => Boolean(session?.can_manage_templates),
  canRun: () => !elements.launchTemplate.disabled,
  launch,
  refresh: async () => {
    await loadCatalog();
    if (session) await loadJobs();
  },
});
templateView.render(null);
showView();
window.addEventListener("hashchange", () => showView(true));
initialize();
setInterval(() => {
  if (
    !loadingHistory &&
    jobs.some((job) => ["queued", "running", "cancelling"].includes(job.status))
  )
    loadJobs();
}, 2000);

setInterval(() => {
  if (
    session &&
    location.hash === "#schedules" &&
    document.visibilityState === "visible"
  )
    schedulesView.refresh({ quiet: true }).catch(() => {});
}, 10000);

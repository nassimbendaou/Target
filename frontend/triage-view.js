import { icon } from "./icons.js";
import { failureRows, triageCategories } from "./triage.js";

const get = (id) => document.getElementById(id);
const filter = get("triage-filter");
const list = get("triage-list");

function element(tag, value = "", className = "") {
  const node = document.createElement(tag);
  node.textContent = value;
  node.className = className;
  return node;
}

function action(label, detail, symbol, primary, onClick) {
  const button = element(
    "button",
    label,
    primary ? "primary-button" : "secondary-button",
  );
  button.type = "button";
  button.prepend(icon(symbol));
  button.setAttribute("aria-label", `${label}: ${detail}`);
  button.addEventListener("click", onClick);
  return button;
}

function labelFor(row) {
  return `${row.name}, run ${row.id.slice(0, 8)}`;
}

function card(row, inspect, compare) {
  const item = element("li", "", "panel triage-card");
  item.dataset.triageRun = row.id;
  const body = element("div", "", "triage-card-main");
  const heading = element("h2", row.name);
  heading.dir = "auto";
  const meta = element("p", "", "triage-meta");
  meta.append(
    element("span", `${row.group} / ${row.target}`),
    element("span", `#${row.id.slice(0, 8)}`, "triage-id"),
  );
  if (row.at && Number.isFinite(Date.parse(row.at))) {
    const time = element(
      "time",
      new Date(row.at).toLocaleString(undefined, {
        dateStyle: "medium",
        timeStyle: "short",
      }),
    );
    time.dateTime = row.at;
    meta.append(time);
  }
  const reason = element("div", "", "triage-reason");
  const badge = element("strong", row.reason.label, "triage-reason-badge");
  badge.dataset.reason = row.reason.kind;
  reason.append(badge, element("p", row.reason.hint));
  body.append(heading, meta, reason);
  const actions = element("div", "", "triage-actions");
  const target = labelFor(row);
  const evidence =
    row.reason.kind === "interrupted"
      ? "timeline"
      : row.hasOutput
        ? "output"
        : "detail";
  const label = {
    timeline: "View timeline",
    output: "View output",
    detail: "Inspect run",
  }[evidence];
  const symbol = {
    timeline: "timeline",
    output: "terminal",
    detail: "inspect",
  }[evidence];
  actions.append(
    action(label, target, symbol, true, () => inspect(row.id, evidence)),
  );
  if (row.baselineId) {
    actions.append(
      action("Compare with previous success", target, "compare", false, () =>
        compare(row.id, row.baselineId),
      ),
    );
  } else {
    actions.append(
      element(
        "p",
        "No earlier success for this template in recent history.",
        "triage-no-baseline",
      ),
    );
  }
  item.append(body, actions);
  return item;
}

export function createTriageView({ inspect, compare, refresh }) {
  let rows = [];
  let state = "loading";
  let hasSnapshot = false;
  let printed;

  filter.add(new Option("All reasons", ""));
  for (const { id, label } of triageCategories)
    filter.add(new Option(label, id));

  function draw() {
    const status = get("triage-status");
    const unavailable = state === "loading" || state === "signed-out";
    const stale = state === "error";
    const countsUnavailable = unavailable || stale;
    const visible = rows.filter(
      (row) => !filter.value || row.reason.kind === filter.value,
    );
    const signature = JSON.stringify([state, hasSnapshot, filter.value, rows]);
    if (printed === signature) return;
    printed = signature;
    filter.disabled = rows.length === 0;
    get("triage-count").textContent = countsUnavailable
      ? "—"
      : String(rows.length);
    get("triage-timed-out").textContent = countsUnavailable
      ? "—"
      : String(rows.filter((row) => row.reason.kind === "timeout").length);
    get("triage-with-baseline").textContent = countsUnavailable
      ? "—"
      : String(rows.filter((row) => row.baselineId).length);
    status.hidden = !stale;
    status.textContent = !hasSnapshot
      ? "Could not load history. Refresh runs to try again."
      : rows.length
        ? "Could not refresh history. Showing the last loaded failures."
        : "Could not refresh history. The last loaded history contained no failures.";
    const label = get("triage-visible-count");
    const total = `${visible.length} of ${rows.length} ${rows.length === 1 ? "failure" : "failures"}`;
    if (unavailable) label.textContent = "Loading recent runs…";
    else if (!stale) label.textContent = total;
    else if (!hasSnapshot) label.textContent = "History unavailable";
    else if (!rows.length)
      label.textContent = "No failures in last loaded history";
    else label.textContent = `${total} in last loaded history`;
    list.replaceChildren(...visible.map((row) => card(row, inspect, compare)));
    list.hidden = !visible.length;
    const empty = get("triage-empty");
    empty.hidden =
      Boolean(visible.length) ||
      unavailable ||
      (state === "error" && !rows.length);
    get("triage-empty-title").textContent = rows.length
      ? "No failures match this reason"
      : "No recent failures";
    get("triage-empty-message").textContent = rows.length
      ? "Choose another reason to see more results."
      : "None of the latest local runs failed or timed out.";
  }

  filter.addEventListener("change", draw);
  get("triage-refresh").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    button.disabled = true;
    try {
      await refresh();
    } finally {
      button.disabled = false;
    }
  });

  return {
    render(jobs, historyState, snapshotAvailable) {
      rows = historyState === "signed-out" ? [] : failureRows(jobs);
      state = historyState;
      hasSnapshot = snapshotAvailable;
      if (state === "signed-out") filter.value = "";
      draw();
    },
  };
}

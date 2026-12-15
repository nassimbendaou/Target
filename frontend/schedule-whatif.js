const stateLabels = {
  enabled: "Enabled",
  paused: "Paused",
  review_required: "Review required",
};
const reasons = {
  maintenance: "Maintenance window",
  schedule_paused: "Schedule paused",
  review_required: "Review required",
  schedule_changed: "Schedule changed",
};

export function describeGap(seconds) {
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  const rest = seconds % 60;
  return [
    hours ? `${hours} h` : "",
    minutes ? `${minutes} min` : "",
    rest ? `${rest} s` : "",
  ]
    .filter(Boolean)
    .join(" ");
}

export function formatComparisonTime(value, zone) {
  try {
    return new Intl.DateTimeFormat(undefined, {
      timeZone: zone,
      year: "numeric",
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      timeZoneName: "shortOffset",
    }).format(new Date(value));
  } catch {
    return value;
  }
}

function node(tag, label) {
  const child = document.createElement(tag);
  child.textContent = label;
  return child;
}

function time(value, zone) {
  const child = node("time", formatComparisonTime(value, zone));
  child.dateTime = value;
  return child;
}

function side(label, { timezone, state, longest_gap: gap }) {
  const item = node("li", "");
  item.append(node("strong", `${label} · ${stateLabels[state]} · ${timezone}`));
  const result = node(
    "p",
    gap ? describeGap(gap.seconds) : "Interval unavailable",
  );
  if (gap) {
    const dates = node("p", "");
    dates.append(
      time(gap.starts_at, timezone),
      " → ",
      time(gap.ends_at, timezone),
    );
    item.append(result, dates);
  } else {
    item.append(result);
  }
  return item;
}

function changes(label, slots, zone) {
  const details = node("details", "");
  const list = node("ol", "");
  list.className = "planning-entries";
  for (const { scheduled_for: instant, reason } of slots) {
    const item = node("li", "");
    item.append(
      time(instant, zone),
      ` · ${reasons[reason] ?? "Reason unavailable"}`,
    );
    list.append(item);
  }
  details.append(node("summary", `${slots.length} ${label} · ${zone}`), list);
  return details;
}

export function renderScheduleComparison(container, snapshot) {
  const { as_of, until, saved, draft, added, removed } = snapshot;
  const summary = `${removed.length} planned slots removed · ${added.length} added`;
  const window = node("p", "30-day window: ");
  window.append(time(as_of, "UTC"), " → ", time(until, "UTC"), " (UTC)");
  const intervals = node("ul", "");
  intervals.className = "schedule-whatif-intervals";
  intervals.append(side("Saved", saved), side("Draft", draft));
  const notes = node(
    "p",
    "Only intervals with both endpoints in this window are counted. These are planned slots, not guaranteed executions or service coverage.",
  );
  container.replaceChildren(node("h3", summary), window);
  container.append(
    node("h4", "Longest interval between planned slots"),
    intervals,
    notes,
  );
  if (!added.length && !removed.length)
    container.append(
      node("p", "No planned slots added or removed in this window."),
    );
  if (removed.length)
    container.append(changes("removed", removed, saved.timezone));
  if (added.length) container.append(changes("added", added, draft.timezone));
  container.hidden = false;
  return summary;
}

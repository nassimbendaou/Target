const prefix = "#schedules?";
const schedulePattern =
  /^schedule-[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/;
const timePattern = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+00:00$/;

export function parseReceiptLink(hash) {
  if (!hash.startsWith(prefix)) return null;
  if (hash.length > 150) return {};
  const parts = new URLSearchParams(hash.slice(prefix.length));
  const scheduleId = parts.get("schedule_id");
  const due = parts.get("scheduled_for");
  if (
    parts.size !== 2 ||
    !schedulePattern.test(scheduleId ?? "") ||
    !timePattern.test(due ?? "")
  )
    return {};
  const date = new Date(due);
  if (
    !Number.isFinite(date.getTime()) ||
    date.toISOString().replace(".000Z", "+00:00") !== due
  )
    return {};
  return { scheduleId, due };
}

export function receiptHref(scheduleId, due) {
  const hash =
    prefix +
    new URLSearchParams({ schedule_id: scheduleId, scheduled_for: due });
  return parseReceiptLink(hash)?.scheduleId ? hash : null;
}

export function exactReceipt(link, scheduleId, entries) {
  if (!link?.scheduleId || scheduleId !== link.scheduleId) return null;
  const matches = entries
    .slice(0, 10)
    .filter((entry) => entry.scheduled_for === link.due);
  return matches.length === 1 ? matches[0] : null;
}

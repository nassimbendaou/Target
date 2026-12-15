# Product direction: explain every planned occurrence

Target should make it easy to answer one concrete operations question:
**What was supposed to happen, what did Target actually decide, and what ran?**
This is a proposal, not a feature announcement. Keep it in the existing
Planning and Jobs surfaces rather than adding another dashboard.

## 1. A receipt for every recorded occurrence

Open an occurrence from the agenda to see its due instant, the recorded
decision and time, and why. If a job was queued, link to that run and show
its **separate** execution state. An accepted run is not a successful run.
Keep the schedule revision and effective approved inputs or references
immutable for that occurrence. Edits to names, templates, rules, time zones,
or maintenance windows must not change its account of the past. For older
records without this evidence, say what was not recorded rather than
reconstructing it.

## 2. Keep intent, effective settings, and forecasts apart

- **Intent:** draft and saved rules describe what people want to schedule.
- **Effective at the decision:** the scheduler used a particular saved rule,
  approved template, and applicable maintenance settings at the due instant.
- **Forecast:** computed future dates, maintenance exclusions and same-time
  worker risks are projections, not outcomes or reserved capacity.

Use explicit labels on screen. Show the rule's local time for projections and
retain a stable UTC reference for recorded evidence. Make “change draft and
preview” easy without saving or starting a run.

## 3. Export a receipt people can safely share

Offer a separate, deliberately redacted export of one occurrence: due and
recorded times, decision, reason, and non-sensitive version references.
Do not include raw logs, secrets, input contents, user identities, inventory
hosts, or machine paths. Make omissions explicit, and use the same permission
checks as viewing the receipt. Treat export as a download, not outbound
delivery or an automation trigger.

Start with the in-app receipt and regression tests that prove history is stable
after an edit. Add redacted export only after its field allowlist and access
rules are verified.

## Compare two existing receipts

In **Schedules → Recorded decisions**, select two occurrences from the
current schedule's displayed journal. The comparison separates what the
scheduler decided, the linked run's current state, and the captured input
fingerprint. A matching fingerprint describes captured inputs, not the
execution environment; different fingerprints do not explain why a run
failed. If either fingerprint is unavailable, the comparison says Unknown.
Comparing receipts does not change or launch anything.

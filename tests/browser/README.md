# Mocked browser regression

From the repository root, with Python Playwright and its Chromium browser available:

```sh
python tests/browser/jobs_notice.py
```

Set `TARGET_TEST_CHROMIUM` to use an existing compatible Chromium executable.
This check intercepts all requests. It does not start the API, connect to
Keycloak, or launch a job. It is an optional browser check, separate from the
normal Node and backend test suites.

The same setup can check receipt passage retrieval with
`python tests/browser/passages_keyword.py`. The real receipt component runs
against intercepted responses; no model, server, or data source is contacted.

Use `python tests/browser/planning_quiet.py` for the mocked two-schedule case:
a peer update refreshes collisions without clearing the selected receipt draft.

Use `python tests/browser/compare_lifecycle.py` to check Compare's recorded
lifecycle panel in mocked Chromium on desktop and mobile.

Use `python tests/browser/triage_history.py` to distinguish a failed history
load, a stale snapshot, and a confirmed zero failures on desktop and mobile.

Use `python tests/browser/template_schedule_impact.py` to check the notice
before saving changed execution inputs in the template editor.

Use `python tests/browser/interruption_labels.py` to check the interruption
labels and retained output in Triage and the run timeline.

Use `python tests/browser/template_unavailable.py` to check guidance for an
unavailable template across viewer, operator, and administrator roles.

Use `python tests/browser/jobs_selection.py` to check that an explicitly
selected run is not silently replaced when it leaves recent history.

Use `python tests/browser/jobs_started.py` to check that the Jobs Started column
shows a timestamp only when a start was recorded, on desktop and mobile. Set
`TARGET_TEST_SCREENSHOTS` to an existing directory to save optional captures.

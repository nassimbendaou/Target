# Passages to verify

Open a saved **Occurrence receipt** in **Schedules → Planning agenda**, then
search **Passages to verify**. Try `success`, `annulation`, `maintenance` or
`worker busy`. Up to three results open the selected decision or the exact
linked run's timeline event. These are navigation suggestions, **not a
verdict** about a claim or a reason to run a job. If Jobs cannot open a cited
event, the passage stays visible with its event reference; this is a navigation
limit, not evidence that the event did not occur.

The search covers the selected recorded decision and up to 32 known events
from its explicitly linked job. It does not read logs, input snapshots, actor
details, inventory, file paths, or any other run's events. For a skipped
occurrence or a missing run, it searches the recorded decision only. French
and English keywords work even though the fixed source labels are in English.
No model is installed or loaded by default.

## Browser API

`POST /api/schedules/{schedule_id}/passages` requires a local-origin Keycloak
session and its existing CSRF token. All signed-in roles can read. The JSON
body can be `{"scheduled_for":"2027-01-08T09:00:00+00:00","query":"success"}`.
To bypass the optional model for this request, add `"keyword_only": true`.
No other value or extra field is accepted. Use the recorded canonical UTC time and a single-line query of 2–160
characters. There is no caller-provided job ID or URL. Another schedule or
unrecorded occurrence returns 404; a valid search with no matching terms
returns an empty result. The request body is not written to SQLite or the
access log, and query-string parameters are rejected.

The response carries `mode` and `passages`. Each passage has fixed `kind`,
`title`, and `text`, plus `job_id` and `event_id` (both null for a decision).
A run link contains only the canonical linked UUID and the numeric event
reference. Errors and malformed or unrecognized event types never expose
raw evidence. Machine REST, MCP and monitoring credentials do not expose
this browser action.

## Optional local order

Default search uses a small lexical ranker over the fixed labels and aliases.
The optional multilingual model only reorders up to five already matching
candidates from the same receipt. It cannot broaden scope, add evidence on an
empty search, or return a verification decision. Its output is never used to
launch, cancel or approve anything.

To opt in on a private host, use the [reranking experiment's manual model
provisioning commands](../experiments/evidence_rerank/README.md#run-locally)
and the experiment's isolated CPU environment; it must also have Target's
regular Python dependencies. Use the same three pinned files and set
`TARGET_PASSAGES_MODEL_DIR` to their local directory before starting
`python server.py`. The browser labels model-reordered results and offers **Retry using keywords
only** for that search. This restores keyword order without touching the model
or changing future searches. Unset the variable and restart to disable model
ranking server-wide. Do not
put model files in Git or serve the model directory. There is no automatic
download, hosted inference, dependency installation or extra listener.

The model and tokenizer load only on the first search with multiple lexical
matches. Files must pass the pinned SHA-256 checks before ML imports. A
concurrent search uses lexical fallback rather than waiting for the model.
Missing files, unavailable packages or an inference failure keep the search
lexical, with an explicit `lexical_fallback` indicator and no query or path
listed in model error logs. Restart after correcting the local setup.
The model is optional; the recorded evidence and navigation work without it.

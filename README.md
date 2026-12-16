# Target

Target is a local Ansible operations prototype. It runs approved, read-only
workflows against `localhost` and helps operators answer three questions:
what is planned, what actually happened, and what evidence exists. Target
records local job and schedule history in SQLite.

| What you want to do                                    | Where to start                                                                  |
| ------------------------------------------------------ | ------------------------------------------------------------------------------- |
| Start the local dashboard and run an approved playbook | [Run it](#run-it)                                                               |
| Preview a change before saving a schedule              | [Calendar preview and observed history](#calendar-preview-and-observed-history) |
| Explain a scheduler decision or inspect a run          | [Occurrence receipt](#occurrence-receipt) and [Run timeline](#run-timeline)     |
| Try a standalone synthetic evidence review             | [Offline experiments](#offline-experiments)                                     |
| Follow project delivery                                | [Target Kanban](https://github.com/nassimbendaou/Target/issues/26)              |

**Current boundary:** localhost development only. No shared deployment is
documented here, and this prototype does not support remote execution, remote
inventory, or production secrets. The local worker is not a security sandbox.
See [Scope and safety](#scope-and-safety).

## Run it

Start local Keycloak in its own terminal:

```sh
nix develop --command python -m dev.keycloak
```

This provisions a `target` realm on `http://127.0.0.1:8180`, with `viewer`, `operator`, and `admin` development users. Random credentials are stored privately in `.data/keycloak/accounts.json`; they are never committed or printed. The separate `bootstrap-admin` account is only for Keycloak administration. Restarting preserves credentials and existing realm data. This is a local development setup, not a production identity deployment. The client uses authorization code flow with S256 PKCE and one exact callback URL; password and implicit grants and public registration are disabled. See [Keycloak realm imports](https://www.keycloak.org/server/importExport).

From the Nix shell, install the locked frontend dependencies once, then run the API and Vite in separate terminals:

```sh
nix develop --command npm ci
nix develop --command python server.py
# In another terminal:
nix develop --command npm run dev
```

Open <http://127.0.0.1:5173> and sign in with Keycloak. Use that exact origin: the local client does not register wildcard callbacks, `localhost`, or the preview port. Viewers can inspect history and inventory; operators and administrators can also launch and cancel runs. Choose a job template and select **Run template**, or launch it from **Templates**. Filter history by workflow group, template, or status. Each run records its template definition, inventory name, target group, and resolved host names; later template renames do not rewrite history. Existing runs retain their original inline localhost inventory label.

The dashboard refreshes active runs every two seconds and retains the latest 100,000 output characters, including output produced before cancellation or timeout. Output follows the latest lines while you are at the bottom; scroll up to read earlier lines. You can cancel a queued or running job from its details panel. To run the checks:

```sh
nix develop --command python -m unittest discover -s tests -v
nix develop --command ansible-playbook -i inventories/local.yml --limit control playbooks/smoke.yml
nix develop --command npm test
nix develop --command npm run build
```

The Nix flake pins Python, Ansible, Node, and Prettier. `package-lock.json` pins Vite and its dependencies. Frontend source lives in `frontend/`; Vite proxies `/api` to the Python server on port 8000 and restricts file serving to that directory. The API does not serve the frontend. Job history is saved in `.data/target.sqlite3` and is ignored by Git.

### Check the local frontend and API

Run these from the same computer, without adding credentials or cookies:

```sh
curl --max-time 3 -sS -o /dev/null -w 'Frontend: %{http_code}\n' http://127.0.0.1:5173/
curl --max-time 3 -isS http://127.0.0.1:5173/api/auth/session
```

The first request should return `200`. The second should return HTTP `401`
with `{"error":"Sign in with Keycloak"}` when signed out: that is an expected
Target API response, not a proxy error. If the frontend returns `200` but
the session request returns a proxy error such as `502`, check that the
API is listening on `127.0.0.1:8000`. These checks do not test sign-in.

## Custom templates and grouping

From **Templates**, an administrator can use **New template** to set a name, description, workflow group, approved playbook, inventory, and inventory target group. The workflow group is a display label; the target group is a selection from the approved local inventory. Use **Group by** to browse the same templates by workflow group or inventory. Target currently has one approved inventory, **Local development**.

Viewers can browse templates and runs. Operators can run templates, and administrators can also create, edit, or archive custom templates. Built-in templates are read-only. Custom definitions persist in SQLite. An edit affects future runs only; jobs already queued or finished retain their original definitions and captured files. Archiving removes a template from launch options, not from historical runs. If another tab changes a template while you're editing it, refresh and reopen it rather than overwriting the newer version.

For a new playbook, add it to `playbooks/` in a reviewed change and register its stable ID, friendly name, and bundled file in `PLAYBOOKS` in `backend/catalog.py`. Only self-contained, read-only playbooks compatible with the approved localhost target groups belong in this catalog. Restart the API to pick up the change. The editor accepts references only: it does not upload YAML, add inventories, execute scripts, or pass arbitrary paths, extra variables, credentials, or flags to Ansible.

## Scheduled runs

Use **Schedules → Create schedule** as an administrator. Choose an approved local template and an IANA time zone, such as `Europe/Paris`. Supported recurrence options:

- **Daily** at a local time.
- **Weekly** on one or more weekdays at a local time.
- **Monthly by date** on day 1–31. A month without that date is skipped.
- **Monthly by weekday** on the first, second, third, fourth, or last selected weekday. Add up to 12 times to a single schedule, for example **First → Tuesday at 09:00** and **Second → Thursday at 16:30**, both in **Europe/Paris**. Each row has its own local time and uses the schedule's time zone. If two rows land on the same instant (for example **Fourth** and **Last** Thursday at the same time), Target creates only one run. Existing single-time schedules keep working without a migration.

Preview and Save both reject identical monthly time rows and focus the later row. Different rules that land on the same instant are still allowed.

The next occurrence and the most recent attempt are displayed in the schedule's time zone. If a local time does not exist when the clock jumps forward, it is skipped. When the clock goes back and a time happens twice, only its first occurrence is eligible. Schedule dates are calculated with Python's [IANA time-zone support](https://docs.python.org/3/library/zoneinfo.html).

The local API must be running at the scheduled time; the browser can be closed. An occurrence during downtime, more than 30 seconds late, or blocked by the single active worker is skipped. Missed intervals are never backfilled. The job and next schedule cursor are saved in one SQLite transaction, so overlapping ticks or a restart cannot repeat a dispatched occurrence. If the API stops after creating the job, normal run recovery records the interruption instead of silently retrying it.

All signed-in users can read schedules; only administrators can create, edit, pause, enable, or remove them. Removing a schedule does not remove jobs or cancel an already queued run. A template rename does not change execution. If its approved playbook bytes, inventory, configuration, or target changes, review the schedule before enabling it again. Archived templates cannot dispatch. Scheduled jobs use the same local worker and immutable input snapshots as manual launches. The run timeline records the local scheduler, schedule name, and intended occurrence as a system event.

### Calendar preview and observed history

A preview shows up to ten future **calendar** occurrences using the scheduler's time-zone and recurrence logic. It is not a promise that a run will be created. A paused or blocked schedule's preview is hypothetical, and previewing an unsaved draft does not create, change, or run anything.

When editing a saved schedule, choose **Preview changes** to compare eligible
occurrences across the full next 30 elapsed UTC days, not just the ten dates shown
in the calendar. It shows added or removed slots and the longest gap **between
two eligible occurrences** on each side. For example, a maintenance change can
turn a daily 24-hour gap into 96 hours. Missing endpoints yield no duration; the
result neither predicts downtime nor guarantees that any run will start. A
preview never saves the draft, launches a job, or updates the journal.

The **Planning** agenda separates planned occurrences from recorded evidence.
Projected dates describe the calendar; a recorded decision describes what the
local scheduler actually observed. A planned slot alone is not evidence that
anything ran.

The schedule journal records actual decisions in UTC: **Run created** (`enqueued`), **Worker busy** (`worker_busy`), **Maintenance window** (`maintenance_window`), **Before scheduler start** (`before_scheduler_start`), or **Past the dispatch window** (`past_dispatch_window`). Each entry separates the intended `scheduled_for` timestamp from the scheduler's `recorded_at` timestamp. A run being created means a job was queued, not that it started or succeeded. A timestamp before scheduler start is not proof of an outage. If the clock or process skips several occurrences, the journal describes only the persisted due occurrence the scheduler evaluated, not every elapsed calendar date. There is no backfill of earlier history and no catch-up execution.

The latest 100 observed decisions per schedule are retained. Changes to a schedule's recurrence or time zone do not rewrite previously recorded UTC timestamps. Removing a schedule removes its journal but keeps its jobs and usual run evidence.

Signed-in users can read `GET /api/schedules/{id}/preview?count=5` (range 1–10) and `GET /api/schedules/{id}/journal?limit=20` (range 1–50). Administrators can use `POST /api/schedules/preview` with `{"rule": ..., "count": 5}` for a draft, using the existing local-origin and CSRF checks. These are application routes, not part of the machine integration credentials.

### Occurrence receipt

Open **Occurrence receipt** on a recorded decision in the Planning agenda. The receipt separates the intended UTC time, the decision actually recorded, and the linked run's current status. For a scheduled run with a captured snapshot, it shows the stored SHA-256 snapshot revision. This fingerprint verifies the recorded manifest digest, not the executable bytes or today's template. Edits to the schedule or template do not rewrite it. If no run was created or the captured evidence is missing, Target reports that rather than guessing.

Each journal entry includes `receipt: {job_status, snapshot_revision}`. Both fields are nullable. For a skipped occurrence they do not apply; for an enqueued occurrence, a null value signals unavailable or unrecognized evidence. Only a canonical linked run ID is returned, and no raw inputs, output, identities, or paths are included. The receipt uses the existing signed-in browser journal; machine credentials cannot read it. No export or job action is added.

Use [Passages to verify](docs/RECEIPT-PASSAGES.md) within a receipt to find its
recorded decision or jump to its linked run's exact timeline event. The
search is read-only and local, with optional model ranking off by default.

Use the Planning agenda to compare two recorded receipts from the same
schedule's retained journal. Decision, linked run state, and captured revision
remain separate; unknown evidence does not count as a match. A matching revision
does not establish that the environment was identical or that a change caused an
outcome.

### Schedule collision radar

Preview flags when another eligible schedule is due at the exact same instant, even if its local time or time zone differs. It checks the requested projected occurrences (up to 10) within the first 30 elapsed UTC days. Both schedules must be eligible for that occurrence: paused schedules, templates awaiting review, and times covered by maintenance are not included. It neither predicts the winner or a skipped run nor estimates overlap based on run duration. Both schedules compete for one worker, but this read-only warning changes no scheduling or dispatch behavior.

In the authenticated preview response, `collisions` is an array of `{scheduled_for, schedules: [{id, name, timezone}]}` entries. Each uses the existing UTC occurrence timestamp and lists only the other eligible schedules. For a draft preview, optional `schedule_id` excludes the saved copy being edited; pass `enabled: false` for a paused draft and `template_id` to validate the proposed approved template. These fields are read-only and not exposed via machine REST or MCP.

### Temporary maintenance

Each schedule can have one optional, non-recurring maintenance window. It applies to that schedule only and skips due occurrences from the start (inclusive) to the end (exclusive). The intended occurrence time governs, not the scheduler's poll time. The recurrence stays enabled and continues normally after the window ends; skipped runs are never queued later. Manual launches, already queued or running jobs, and other schedules are unaffected. The calendar retains and labels dates covered by the window. Only normally eligible occurrences that the scheduler actually skips because of maintenance receive a maintenance journal entry. Startup and late skips retain their original decisions. Changing or clearing the window does not rewrite the journal.

API maintenance timestamps must have whole seconds and a known explicit UTC offset or `Z`, e.g. `2027-01-08T22:00:00+01:00`. Target returns canonical UTC timestamps, so editing the recurrence time zone does not shift an existing maintenance window. On schedule creation or update, send `"maintenance": {"starts_at": "...", "ends_at": "..."}`; omitted on update preserves the existing window, and `null` clears it. Draft previews accept the same optional field. Preview responses return the configured `maintenance` or `null`, and `maintenance_occurrences` identifies matching entries in the unchanged `occurrences` array.

## Compare runs

Open **Compare** or choose **Compare run** from a finished job's details to make it the candidate. All signed-in roles can compare runs. This view uses the latest 100 jobs already returned by the authenticated history API, independently of the Jobs filters. It does not launch jobs, send logs elsewhere or save selections outside the page.

- The default candidate is the newest finished job. The suggested baseline is the most recent earlier success on that template, then an earlier run on it, then another run on it, then any other finished job. Select either side manually, swap them, or use **Inspect** to return to a specific log. Refresh keeps both selections while they remain in history.
- **Hide unchanged** keeps unknowns visible. Missing exit codes or legacy snapshots never count as a match. Hashes are compared in full; **Full SHA-256** expands the values.
- The duration change is candidate minus baseline, only for successful runs of the same captured revision and target. Interrupted or unstarted executions have no reliable duration. These are individual observations, not a performance benchmark.
- **Recorded lifecycle** shows the first differing event type and its reference on each side. Unsupported or incomplete event sequences are unknown. Matching records do not establish identical execution or explain why a run ended.
- The output preview locates the first differing line in the retained text, not necessarily the complete logs. It doesn't normalize temporary paths, timestamps or whitespace. Missing output is reported as unavailable.

## Monitoring integrations

Target can expose read-only, aggregate run counts by status through a Prometheus scrape endpoint, a REST endpoint usable by a Zabbix HTTP agent, and a local MCP stdio tool. These integrations are disabled by default and use a dedicated monitoring token. They do not expose job logs or let external tools launch runs.

A separate, opt-in diagnostics scope can list a bounded page of run IDs and recorded outcome categories through REST and MCP. It never includes logs, users, host data, command parameters, or timestamps, and neither token grants application access.

See [Monitoring and diagnostics setup](docs/INTEGRATIONS.md) for configuration and localhost requirements.

## Offline experiments

These are separate from the operational dashboard. They use synthetic inputs,
do not connect to a real service, and cannot launch or approve changes.

### Change contract lab

Build the twelve-scenario demo from the repository root with Node.js. Choose an
output path that does not exist; the builder will not overwrite a file.

```sh
node experiments/change_contract/build-demo.mjs /tmp/target-change-demo.html
node --test experiments/change_contract/evaluator.test.js
```

Open the HTML directly in a modern browser. No server, npm install, credentials,
or internet connection is needed. Inspect a frozen synthetic contract and its
observations, then download an unsigned JSON reviewer dossier for one scenario.
A synthetic verdict and its references are not an authentic audit record. See
[the change contract demo guide](experiments/change_contract/DEMO.md).

### Offline AWX / change-ticket reconciliation

The [reconciliation experiment](experiments/offline_reconciliation/README.md)
compares synthetic local JSON ledgers by exact AWX instance and job ID. Its
expected target scope is declared independently of the execution ledger. A
matching reference is not proof of coverage, and a missing record in the
supplied ledger does not mean the job did not run. There is no live connection
to AWX or ServiceNow, no import into Target, and no support for their real
export schemas.

Run the fixture tests from the repository root:

```sh
python -m unittest discover -s experiments/offline_reconciliation -q
```

### Evidence experiments

The [frozen evidence oracle](experiments/evidence_oracle/README.md) defines 60
core fixtures and 13 supplemental edge cases. Its acceptance criteria are
specified before implementation; this is not evidence that a runtime evaluator
passed them or that real sensors are trustworthy. The
[NLI experiment](experiments/evidence_nli/README.md) and
[reranking experiment](experiments/evidence_rerank/README.md) document separate
evaluations. Ranking can bring relevant passages forward; it does not make
them proof.

## Backend layout

The local API starts a short-lived worker process for each run, with no new dependencies or network interfaces:

```text
server.py               Root launcher
backend/
├── server.py           Entry point and server lifetime
├── api.py              HTTP routes, validation, and response headers
├── auth.py             Keycloak login, server-side sessions, role policy
├── jobs.py             Job lifecycle, snapshots, worker supervision, cancellation
├── supervisor.py       Private worker pipes, log streaming and process termination
├── worker.py           Per-run launcher for approved Ansible playbooks
├── storage.py          SQLite schema, recovery, connections, and history
├── schedules.py        Time-zone recurrence and durable schedule state
├── environment.py      Allowlisted child-process environment
├── catalog.py          Approved playbooks, built-in templates, resolved inventory
└── templates.py        Validated, versioned custom definitions in SQLite
```

`TargetApp` coordinates execution using `JobStore`. Job-state changes and lifecycle events still share one transaction; process start, cancellation, and completion still share one lock. The existing jobs endpoints, database location, history format, and `python server.py` command are unchanged. You can also start it with `python -m backend.server`. Ruff checks the entire repository so new Python modules are covered automatically.

## Local worker

**Run template** starts the fixed Ansible command for the chosen bundled playbook. There is no separate worker service to start. The API stages only the startup-approved snapshot and hands approved playbook and target references plus the manifest to a per-job worker over anonymous, inherited pipes. The worker has no network listener, session credentials, or database handle. Only its private result pipe can report a start or a return code; Ansible output is just log text. The worker selects the approved target group itself and always forces the local connection. Browser users cannot supply scripts, CLI flags, inventory paths, variables, or destination hosts.

The API owns the 90-second deadline, cancellation, output retention and job history. It kills the worker's process group on timeout, cancellation or shutdown. Loss of the controller pipe also stops the group if the API is killed. On restart, unfinished runs are marked interrupted, never automatically rerun. A private file lease prevents a new worker from dispatching while the previous group is still supervised. Staging is cleaned on completion; after an abrupt API stop, the next startup or launch reclaims leftover staging once the worker lease is available.

**Process separation is not a security sandbox.** The worker and Ansible still run as the local API user; do not run Target as root or put untrusted playbooks in the catalog. The bundled playbooks do not request privilege escalation. No remote target, external credential, public listener, or autonomous invocation is supported. A shared production installation would need OS-level isolation, identity and least-privilege policies before those controls could be offered.

## Pull request checks

GitHub Actions runs the same locked Nix shell on pushes to `master` and `feat/**`, and on pull requests targeting `master`. Checks cover Python linting and formatting, workflow validation, frontend formatting, API tests, both real localhost playbooks, and the Vite build. The integration tests use temporary databases and leave your job history unchanged.

To check a workflow change locally:

```sh
nix develop --command actionlint
```

The workflow uses actions pinned to commit SHAs and a read-only repository token. Dependency installation uses `npm ci --ignore-scripts`; the frontend build uses the packages pinned in `package-lock.json`.

## Run timeline

The run inspector's **Run timeline** shows persisted lifecycle events in recorded order: queued, execution started, cancellation requested, and the final outcome. Snapshot preparation and process startup failures are recorded even when execution never starts. On API startup, unfinished runs are marked failed with an interruption-detected event; that timestamp is when Target detected the interruption, not when the process stopped. Events are committed in the same SQLite transaction as their job-state changes. API list and detail responses include the same ordered `events` array.

Launch and cancellation events record the verified user's issuer, stable subject ID, and display name. Identity comes from the server-side session, not browser parameters or forwarded-user headers. The timeline shows the actor on these events. Automatic execution/recovery events and pre-authentication history retain a null actor; no identity is backfilled. Completed older runs retain an empty timeline rather than reconstructed events. Rejected launch/cancel requests do not create lifecycle events. This is local operational history, not a tamper-proof audit log: there is no signing or protection against database edits. No event write/delete API is exposed.

## Scope and safety

### Local authentication and roles

The API requires authentication for catalog and job reads and writes; there is no development bypass. Roles come only from verified Keycloak ID tokens, never request headers or launch parameters. Authlib handles authorization-code/PKCE operations and OIDC claim validation, with joserfc verifying RS256 signatures. Issuer, audience, expiry, and nonce are checked. Login state is bound to an HttpOnly browser cookie, expires after five minutes, and is consumed once. Callback query strings are omitted from API request logs.

The browser receives an opaque HttpOnly, SameSite=Lax cookie, not identity-provider tokens. Session identifiers are hashed in SQLite; sessions expire within five minutes or at the ID token's expiry, whichever comes first. Mutating requests also require an allowed Origin and the session's CSRF token. Signing out of Target revokes its local session but does not terminate Keycloak SSO. Role changes and account revocation take effect at the next sign-in or session expiry, not immediately. The admin role has operator job permissions and can manage custom template definitions; user administration remains in Keycloak.

This is **localhost development only**: cookies are not Secure because the local URLs use HTTP. Keycloak has local caching, no cluster discovery, and a loopback-only HTTP listener. Other applications on the same machine are not isolated by these cookies. HTTPS, Secure cookies, provider logout/revocation integration, and deployment configuration are required before shared or production use.

The regular suite validates cryptography and the API without a live identity provider. To additionally test real Keycloak login for all three generated users, start Keycloak and run:

```sh
TARGET_TEST_KEYCLOAK=1 nix develop --command python -m unittest discover -s tests -p test_keycloak_live.py -v
```

### Templates and inventory

The approved catalog is defined in `backend/catalog.py`. It contains a **Diagnostics** smoke check targeting `control`, and a **Connectivity** check targeting its parent group `development`. `inventories/local.yml` is the real inventory used by both playbooks:

```text
Local development
└── all
    ├── ungrouped (empty)
    └── development
        └── control
            └── localhost
```

The **Inventory** view uses `ansible-inventory --list` to resolve this hierarchy. Group counts include inherited hosts without double-counting them. Selecting a host shows its direct groups and all inherited memberships. Host variables are not exposed through the API.

Inventory, approved playbooks, and built-in templates are managed in the repository. Restart the API after changing them. Administrators can save custom templates in the browser using only these approved inputs. This version accepts only localhost with a local connection. The launch API accepts an approved `template_id`, never a playbook path, inventory path, host pattern, or command. An empty launch request remains compatible with the original smoke-check API.

### Execution input snapshots

At startup, Target captures the bundled playbooks, inventory, and Ansible configuration. Ansible resolves the captured inventory, so the hierarchy shown in the dashboard describes the same inventory used for execution. Repository edits take effect only after restarting the API.

Each launch stores its captured files privately in SQLite alongside the template definition. The API verifies their SHA-256 hashes and input revision against its startup catalog. The worker verifies the staged files again before running them. A missing, altered or unapproved snapshot fails the run without falling back to live repository files. Temporary files are removed after execution, including cancellation and timeout. The run inspector's **Execution inputs** section shows the revision and individual file hashes; source contents are not returned as API metadata. Older runs show that snapshots were not captured.

This covers the bundled self-contained playbooks, not external roles, includes, variable files, secrets, or the host's state. Hashes identify inputs and detect accidental inconsistency; they are not signed audit records or execution isolation. Keep the SQLite database private.

### Runner environment

Inventory discovery and job execution receive an allowlisted environment: the local toolchain's `PATH` and locale settings, plus Target-controlled Ansible settings. Ambient cloud tokens, SSH agent sockets, Python import overrides, and Ansible configuration/plugin overrides are not forwarded. Each process gets a private temporary home and temporary-file directory, removed with its execution workspace. User home-directory Ansible configuration and plugins are not automatically loaded. This follows [Ansible's configuration precedence](https://docs.ansible.com/projects/ansible/latest/installation_guide/intro_configuration.html#environmental-configuration), where environment variables can override configuration files.

This is not a sandbox: approved playbooks still run as the API's operating-system user and can access that user's files and network. `PATH` and installed tools remain trusted; use only the pinned Nix shell and trusted bundled playbooks. No remote execution or credential injection is enabled.

Both servers listen on `127.0.0.1` only. The API checks the host and browser origin, allows one job at a time across all templates, limits a run to 90 seconds, and records the result. Cancelling sends SIGKILL to the local job's process group and records it as cancelled. The UI shows no simulated hosts or jobs.

This is a development slice, not a production automation service. There is no approval record, remote worker, container isolation, remote inventory, or secrets integration yet. Do not expose the local API through a reverse proxy or run it on a shared machine. Those boundaries are required before any remote execution.

# Connect Target to monitoring and diagnostics tools

Target exposes a **read-only, opt-in** aggregate snapshot and an independently
opted-in run diagnostics page. Services can query Target. Target does not
connect to arbitrary REST or MCP servers, accept alerts, or start jobs in
response to monitoring.

Routes are disabled by default. Generate a dedicated token on the Target host
and point the server to it before starting or restarting:

```sh
umask 077
mkdir -p "$HOME/.config/target"
openssl rand -hex 32 > "$HOME/.config/target/monitoring.token"
export TARGET_MONITORING_TOKEN_FILE="$HOME/.config/target/monitoring.token"
nix develop --command python server.py
```

Keep the token file and any copies readable only by the service account(s) that
need them. Do not commit the token, pass it on command lines, or log request
headers. To rotate it, update the file and authorized clients, then restart
Target and any running MCP adapters. This token is not a Keycloak token and
cannot grant access to job details, logs, or mutations.

Target binds to `127.0.0.1:8000` only. These examples apply to services on the
same host **and in the same network namespace**. A container's own loopback
doesn't reach Target. These routes do not open a port, enable CORS, or provide
TLS; don't expose the existing development listener to a network.

## REST and Zabbix

Send `GET http://127.0.0.1:8000/api/integrations/v1/status`, with header
`Authorization: Bearer <monitoring token>`. No query filters or request body
are required. Example response:

```json
{
  "schema_version": 1,
  "jobs_by_status": {
    "queued": 0,
    "running": 0,
    "cancelling": 0,
    "succeeded": 12,
    "failed": 1,
    "timed_out": 0,
    "cancelled": 0,
    "other": 0
  }
}
```

Counts are over **all currently stored runs** in the local database, not the
100 displayed in the UI. They reset when the database is reset/replaced. No
run IDs, users, inventory names, or raw output are returned. Without
configuration the routes return 404; invalid credentials return 401;
temporary database errors return 503.

In [Zabbix HTTP agent](https://www.zabbix.com/documentation/current/en/manual/config/items/itemtypes/http),
create a Text master item (e.g. `target.status`), GET the URL above every minute
with required status code 200 and retrieval mode Body. Add header
`Authorization: Bearer {$TARGET.MONITORING.TOKEN}` using a Secret text user
macro. Add numeric unsigned dependent items with JSONPath
`$.jobs_by_status.failed`, `$.jobs_by_status.timed_out`, or
`$.jobs_by_status.running`. Zabbix server or its proxy performs the check;
loopback must be the one that can reach Target.

## Queue and scheduler health

Use `GET http://127.0.0.1:8000/api/integrations/v1/health` with the same
monitoring bearer token and no query parameters. The existing status response
and MCP tools do not change. Example of an idle Target after startup:

```json
{
  "queue": { "has_waiting_jobs": false, "oldest_wait_seconds": null },
  "scheduler": { "last_success_age_seconds": 1 }
}
```

- Queue age covers only jobs currently in `queued`, measured from their
  creation to the snapshot. Running and cancelling jobs do not count as
  waiting. A null age with `has_waiting_jobs: false` means idle. A null age
  while jobs are waiting means Target cannot establish the oldest timestamp,
  for example after a clock rollback.
- Scheduler age is elapsed time, using the process's monotonic clock, since
  the last successfully completed scheduler pass. An idle pass is a success.
  At startup the age is null until the first success. A failed pass does not
  refresh it. The signal measures the scheduler check, not job outcome.
- The same aggregate observations are exposed on `/metrics`. An age gauge's
  zero is meaningful only when its matching `_known` gauge is 1. Treat a
  failed request or scrape separately from idle and startup. See
  [example alert rules](OPERATIONS-ALERTS.md).

## Prometheus

Add this [scrape configuration](https://prometheus.io/docs/prometheus/latest/configuration/configuration/),
using the token file as readable by the Prometheus service (no token in YAML):

```yaml
scrape_configs:
  - job_name: target
    metrics_path: /metrics
    authorization:
      type: Bearer
      credentials_file: /path/readable/by/prometheus/monitoring.token
    static_configs:
      - targets: ["127.0.0.1:8000"]
```

`target_jobs{status="…"}` is a gauge of stored records per state, not a
monotonic event counter. Example alert expressions:

- Scrape unavailable: `up{job="target"} == 0` for 5 minutes.
- New failures/timeouts, per instance: `sum by (instance) (delta(target_jobs{job="target",status=~"failed|timed_out"}[15m])) > 0`.
  This checks net changes over a window; it is not an exact event count if
  records are removed or the database is replaced during that window.

## Run diagnostics REST

This scope does not use or extend the aggregate monitoring token. Generate a
second independent token, even if aggregate monitoring is already enabled:

```sh
umask 077
mkdir -p "$HOME/.config/target"
openssl rand -hex 32 > "$HOME/.config/target/diagnostics.token"
export TARGET_DIAGNOSTICS_TOKEN_FILE="$HOME/.config/target/diagnostics.token"
nix develop --command python server.py
```

If both scopes are enabled, Target refuses to start with identical token values.
Either scope can be enabled on its own. Rotate the file and restart Target and
the authorized client together. Use the same private file handling as for
monitoring. A diagnostics token does not read aggregate metrics, use Keycloak
session routes, or authorize any job action.

With the local API running, use
`GET http://127.0.0.1:8000/api/integrations/v1/run-diagnostics` with
`Authorization: Bearer <diagnostics token>`. For example, without passing the
token in curl's arguments:

```sh
printf 'header = "Authorization: Bearer %s"\n' "$(cat "$TARGET_DIAGNOSTICS_TOKEN_FILE")" |
  curl -fsS --noproxy '*' --config - 'http://127.0.0.1:8000/api/integrations/v1/run-diagnostics?limit=5'
```

```json
{
  "schema_version": 1,
  "runs": [
    {
      "run_id": "62af4ab9-260a-479d-8a7a-5309f628f316",
      "status": "timed_out",
      "reason": "deadline"
    }
  ],
  "next_cursor": null
}
```

- **Pagination:** `limit` is optional (default 20, range 1–50). Results are in
  reverse insertion order. Pass the previous page's `next_cursor` as `cursor`
  to continue, or stop when it is `null`. Treat cursors as opaque. Newly
  inserted runs do not shift an ongoing page walk; status can still change
  between pages. Start a fresh walk after replacing the database or rotating
  the token. Unknown, repeated or malformed parameters are rejected.
- **Fields:** `run_id` is a canonical UUIDv4 or `null` for older IDs.
  `status` is `queued`, `running`, `cancelling`, `succeeded`, `failed`,
  `timed_out`, `cancelled`, or `other`. `reason` is `none` for other
  outcomes, `deadline` for timeouts, or one of `interrupted`,
  `no_start_recorded`, `nonzero_exit`, and `unclassified_failure` for a
  failure. These categories report recorded evidence, not a diagnosis.
- **Boundaries:** no logs, raw exit codes, actors, timestamps, input snapshots,
  template data, paths, or inventory details. No POST, PUT, job actions, or
  browser access using a session cookie. The route returns 404 when disabled,
  401 for missing/wrong credentials or a browser-origin request, 400 for bad
  pagination, and 503 when the local database cannot be read.

## MCP stdio

Run the MCP client on the same host as Target. Add a local stdio server with
command `/absolute/nix/path/to/python` (or any available Python 3.12+),
arguments `["-m", "backend.monitoring_mcp"]`, working directory set to the
Target checkout (or pass the checkout as `PYTHONPATH` if the client has no
working-directory setting), and
`TARGET_MONITORING_TOKEN_FILE=/absolute/path/to/monitoring.token` in its
environment. The adapter does not add a package dependency. It uses the
[MCP 2025-11-25](https://modelcontextprotocol.io/specification/2025-11-25)
stdio transport, not remote Streamable HTTP. Use a client supporting this
protocol version in legacy/compatibility mode where applicable.

Set only `TARGET_MONITORING_TOKEN_FILE` for the default aggregate-only tool
`target_job_status` (call with `{}`). Set only
`TARGET_DIAGNOSTICS_TOKEN_FILE=/absolute/path/to/diagnostics.token` to advertise
only `target_run_diagnostics` (call with `{"limit": 5}` or with the additional
`cursor` property). If both separate files are supplied, both tools are
advertised. On success, the text result for each tool is the matching REST
JSON. If diagnostics rejects a cursor (for example after token rotation), MCP
reports a pagination error. Re-call without a cursor for a fresh walk; the
adapter does not retry automatically. There is no tool for execution, cancellation, secret access, log access, or calling
other services.

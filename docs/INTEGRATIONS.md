# Connect Target to monitoring tools

Target exposes a **read-only, opt-in** status snapshot. Services can query Target;
Target does not connect to arbitrary REST or MCP servers, receive dashboards or
alerts, or start jobs in response to monitoring.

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

Call `target_job_status` with `{}`. Its text result is the same JSON
snapshot as REST. There is no tool for execution, cancellation, secret access,
log access, or calling other services.

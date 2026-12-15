# Starter alerts for Target

These are opt-in monitoring examples, not automated actions. See [integration
setup](INTEGRATIONS.md) for the monitoring bearer token and localhost
requirements. Neither example connects Target to outside services.

## Distinguish the signals

| What you see                                                | What it means                                                                                                                                                                                                                |
| ----------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Prometheus scrape fails, or Zabbix has no fresh HTTP sample | Target metrics are unreachable or unreadable. Check the listener, network namespace, and monitoring token before diagnosing the scheduler.                                                                                   |
| Scheduler age unknown                                       | Target has not observed a successful scheduler tick in this process yet. A newly started Target can be in this state. Do not treat it as a fresh or stale tick. Persistently unknown is a separate condition to investigate. |
| Scheduler age known and high                                | Target still answers monitoring requests, but its last successful tick is old. Inspect Target's local process and scheduler journal.                                                                                         |
| Queue has no waiting jobs                                   | Idle queue, not a delayed job; an age placeholder is not a measurement.                                                                                                                                                      |
| Queue has waiting jobs but age unknown                      | There is a queue, but the age is not known. Check locally before reporting a delay.                                                                                                                                          |
| Queue age known and high                                    | The oldest queued job is delayed. Inspect **Jobs** and any current run before intervening.                                                                                                                                   |

The scheduler heartbeat does not measure individual run success. A stale
heartbeat or delayed job does not identify a root cause or require a retry.
A missing Prometheus target is different from a failed scrape: the sample
rules assume a configured `job="target"`. Check target configuration and
service discovery separately if that series is absent.

## Prometheus and Grafana

Include [target-health-alerts.yml](examples/target-health-alerts.yml) in
Prometheus `rule_files`. The starter thresholds are a known scheduler age
of **at least 60 seconds** and a known queue wait of **at least 120 seconds**,
each sustained for **2 minutes**. An unreadable scrape has its own 2-minute
rule. Increase thresholds if expected job durations or scrape jitter warrant
it. PromQL matches on the full target labels (apart from metric name), so
one instance's health cannot mask another's. Grafana can query these same
series through Prometheus and needs no direct access to Target.

From the repository root, validate with
[Prometheus promtool](https://prometheus.io/docs/prometheus/latest/configuration/unit_testing_rules/):

```sh
promtool check rules docs/examples/target-health-alerts.yml
promtool test rules docs/examples/target-health-alerts.test.yml
```

The test uses synthetic metrics; it is not a production scrape.

## Zabbix

Create an HTTP agent Text master item `target.health` with
`GET http://127.0.0.1:8000/api/integrations/v1/health`, required HTTP status
200, Body retrieval, and the same secret authorization macro as the status
item. Poll once per minute. Configure dependent items:

| Item key               | JSONPath                               | Type and preprocessing                                                            |
| ---------------------- | -------------------------------------- | --------------------------------------------------------------------------------- |
| `target.queue.waiting` | `$.queue.has_waiting_jobs`             | Numeric unsigned; Boolean to decimal (`true` → 1, `false` → 0).                   |
| `target.queue.age`     | `$.queue.oldest_wait_seconds`          | Numeric float, seconds; convert JSON null to `-1` with the JavaScript step below. |
| `target.scheduler.age` | `$.scheduler.last_success_age_seconds` | Numeric float, seconds; same null handling.                                       |

After JSONPath on the two age items, add this JavaScript preprocessing step:

```js
if (value === "null") return -1;
var seconds = Number(value);
if (!/^\d+$/.test(value) || !isFinite(seconds)) throw "Invalid Target age";
return seconds;
```

Use a missing-fresh-data trigger on `target.health`, e.g.
`nodata(/Target/target.health,3m)=1` (replace `Target` with your host). For
a stale scheduler, require fresh data and scheduler age ≥ 60 over the last
two minutes. For a delayed job, additionally require waiting = 1 over the
same interval and queue age ≥ 120. Add trigger dependencies on the missing-data
trigger so a stale last sample cannot page as a queue or scheduler failure.
The -1 unknown sentinel must not pass either age check. Verify the items and
the `null` preprocessing with your Zabbix version before enabling actions.

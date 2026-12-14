"""Opt-in aggregate monitoring; machine credentials never grant application access."""

import hmac
import os
import re
from pathlib import Path

STATUS_PATH = "/api/integrations/v1/status"
METRICS_PATH = "/metrics"
PATHS = frozenset({STATUS_PATH, METRICS_PATH})
STATES = (
    "queued",
    "running",
    "cancelling",
    "succeeded",
    "failed",
    "timed_out",
    "cancelled",
)


def load_token():
    path = os.environ.get("TARGET_MONITORING_TOKEN_FILE")
    if not path:
        return None
    with Path(path).open("rb") as file:
        raw = file.read(67)
    token = raw.rstrip(b"\r\n")
    if not re.fullmatch(rb"[0-9a-f]{64}(?:\r?\n)?", raw):
        raise ValueError(
            "Monitoring token file must contain 64 lowercase hex characters"
        )
    return token.decode("ascii")


def authorized(headers, token):
    values = headers.get_all("Authorization", [])
    if len(values) != 1 or headers.get("Origin") is not None:
        return False
    value = values[0].encode("latin-1")
    return hmac.compare_digest(value, f"Bearer {token}".encode("ascii"))


def snapshot(store):
    statuses = {status: 0 for status in (*STATES, "other")}
    with store.connect() as db:
        for status, count in db.execute(
            "SELECT status, COUNT(*) FROM jobs GROUP BY status"
        ):
            statuses[status if status in STATES else "other"] += count
    return {"schema_version": 1, "jobs_by_status": statuses}


def exposition(status):
    lines = [
        "# HELP target_jobs Number of stored Target runs by current status.",
        "# TYPE target_jobs gauge",
    ]
    for state, count in status["jobs_by_status"].items():
        lines.append(f'target_jobs{{status="{state}"}} {count}')
    return ("\n".join(lines) + "\n").encode("ascii")

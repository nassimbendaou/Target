"""Opt-in aggregate monitoring; machine credentials never grant application access."""

import hmac
import os
import re
import time
from datetime import datetime
from pathlib import Path

STATUS_PATH = "/api/integrations/v1/status"
HEALTH_PATH = "/api/integrations/v1/health"
METRICS_PATH = "/metrics"
PATHS = frozenset({STATUS_PATH, HEALTH_PATH, METRICS_PATH})
STATES = (
    "queued",
    "running",
    "cancelling",
    "succeeded",
    "failed",
    "timed_out",
    "cancelled",
)


def load_token(variable="TARGET_MONITORING_TOKEN_FILE"):
    path = os.environ.get(variable)
    if not path:
        return None
    with Path(path).open("rb") as file:
        raw = file.read(67)
    token = raw.rstrip(b"\r\n")
    if not re.fullmatch(rb"[0-9a-f]{64}(?:\r?\n)?", raw):
        raise ValueError("Machine token file must contain 64 lowercase hex characters")
    return token.decode("ascii")


def authorized(headers, token):
    values = headers.get_all("Authorization", [])
    if len(values) != 1 or headers.get("Origin") is not None:
        return False
    value = values[0].encode("latin-1")
    return hmac.compare_digest(value, f"Bearer {token}".encode("ascii"))


def _status(db):
    statuses = {status: 0 for status in (*STATES, "other")}
    for status, count in db.execute(
        "SELECT status, COUNT(*) FROM jobs GROUP BY status"
    ):
        statuses[status if status in STATES else "other"] += count
    return {"schema_version": 1, "jobs_by_status": statuses}


def snapshot(store):
    with store.connect() as db:
        return _status(db)


def _queue_health(db):
    queue = db.execute("SELECT created_at FROM jobs WHERE status = 'queued'")
    observed_at = time.time()
    oldest = None
    for (created_at,) in queue:
        try:
            created = datetime.fromisoformat(created_at)
            queued_at = created.timestamp() if created.utcoffset() is not None else None
        except (ValueError, TypeError, OverflowError, OSError):
            queued_at = None
        if queued_at is None or queued_at > observed_at:
            # One unreadable or future timestamp means the oldest age isn't known.
            return {"has_waiting_jobs": True, "oldest_wait_seconds": None}
        oldest = min(oldest, queued_at) if oldest is not None else queued_at
    return {
        "has_waiting_jobs": oldest is not None,
        "oldest_wait_seconds": int(observed_at - oldest)
        if oldest is not None
        else None,
    }


def _health(db, scheduler_age):
    return {
        "queue": _queue_health(db),
        "scheduler": {"last_success_age_seconds": scheduler_age()},
    }


def health(store, scheduler_age):
    with store.connect() as db:
        return _health(db, scheduler_age)


def metrics(store, scheduler_age):
    with store.connect() as db:
        # Keep the existing status counts and the new queue readiness consistent.
        db.execute("BEGIN")
        return exposition(_status(db), _health(db, scheduler_age))


def exposition(status, health):
    lines = [
        "# HELP target_jobs Number of stored Target runs by current status.",
        "# TYPE target_jobs gauge",
    ]
    for state, count in status["jobs_by_status"].items():
        lines.append(f'target_jobs{{status="{state}"}} {count}')

    queue = health["queue"]
    queue_age = queue["oldest_wait_seconds"]
    scheduler_age = health["scheduler"]["last_success_age_seconds"]
    gauges = (
        (
            "target_queue_has_waiting_jobs",
            "Whether any stored run is waiting to start.",
            int(queue["has_waiting_jobs"]),
        ),
        (
            "target_queue_oldest_wait_known",
            "Whether the oldest waiting run age is known.",
            int(queue_age is not None),
        ),
        (
            "target_queue_oldest_wait_seconds",
            "Age of oldest waiting run in seconds; use only when target_queue_oldest_wait_known is 1.",
            queue_age if queue_age is not None else 0,
        ),
        (
            "target_scheduler_last_success_known",
            "Whether the scheduler has completed a successful pass in this process.",
            int(scheduler_age is not None),
        ),
        (
            "target_scheduler_last_success_age_seconds",
            "Seconds since last successful scheduler pass; use only when target_scheduler_last_success_known is 1.",
            scheduler_age if scheduler_age is not None else 0,
        ),
    )
    for gauge, help_text, value in gauges:
        lines.extend(
            (f"# HELP {gauge} {help_text}", f"# TYPE {gauge} gauge", f"{gauge} {value}")
        )
    return ("\n".join(lines) + "\n").encode("ascii")

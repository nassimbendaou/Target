"""Score synthetic START receipt references only; no application integration."""

from datetime import datetime
import re
from uuid import UUID

IDENTITY_FIELDS = ("schedule_id", "scheduled_for", "job_id", "event_id")
RECEIPT_FIELDS = {"kind", *IDENTITY_FIELDS}
UTC_SECONDS = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\+00:00"
)


def _uuid4(value):
    if not isinstance(value, str) or len(value) != 36:
        return False
    try:
        parsed = UUID(value)
    except ValueError:
        return False
    return parsed.version == 4 and str(parsed) == value


def _utc(value):
    if not isinstance(value, str) or UTC_SECONDS.fullmatch(value) is None:
        return False
    try:
        return datetime.fromisoformat(value).isoformat(timespec="seconds") == value
    except ValueError:
        return False


def _valid(proof):
    if type(proof) is not dict or set(proof) != RECEIPT_FIELDS:
        return False
    schedule_id = proof["schedule_id"]
    event_id = proof["event_id"]
    return (
        proof["kind"] == "START"
        and isinstance(schedule_id, str)
        and schedule_id.startswith("schedule-")
        and _uuid4(schedule_id.removeprefix("schedule-"))
        and _utc(proof["scheduled_for"])
        and _uuid4(proof["job_id"])
        and type(event_id) is int
        and 1 <= event_id <= 2**53 - 1
    )


def score(expected, offered):
    if expected is not None and not _valid(expected):
        raise ValueError("Invalid trusted START reference")
    if offered is None:
        return "abstain"
    if not _valid(offered):
        return "schema_error"
    if expected is not None and all(
        offered[name] == expected[name] for name in IDENTITY_FIELDS
    ):
        return "exact"
    return "wrong_proof"

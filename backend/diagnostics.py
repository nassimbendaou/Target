"""Opt-in run diagnostics with no logs, metadata, or user-supplied values."""

import base64
import hmac
import re
from urllib.parse import parse_qsl

from . import monitoring

PATH = "/api/integrations/v1/run-diagnostics"
TOKEN_ENV = "TARGET_DIAGNOSTICS_TOKEN_FILE"
DEFAULT_LIMIT = 20
MAX_LIMIT = 50
STATES = (*monitoring.STATES, "other")
REASONS = (
    "none",
    "deadline",
    "interrupted",
    "no_start_recorded",
    "nonzero_exit",
    "unclassified_failure",
)
UUID4_PATTERN = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}"
)
CURSOR_PATTERN = re.compile(r"[A-Za-z0-9_-]{32}")
CURSOR_CONTEXT = b"target/run-diagnostics/v1\0"


def load_token():
    return monitoring.load_token(TOKEN_ENV)


def require_distinct(monitoring_token, diagnostics_token):
    if (
        monitoring_token
        and diagnostics_token
        and hmac.compare_digest(monitoring_token, diagnostics_token)
    ):
        raise ValueError("Monitoring and diagnostics require different token values")


def authorized(headers, token):
    return not headers.get_all("Cookie", []) and monitoring.authorized(headers, token)


def page_args(value):
    if not isinstance(value, dict) or set(value) - {"limit", "cursor"}:
        raise ValueError("Unknown diagnostics arguments")
    limit = value.get("limit", DEFAULT_LIMIT)
    if type(limit) is not int or not 1 <= limit <= MAX_LIMIT:
        raise ValueError("Invalid diagnostics page size")
    cursor = value.get("cursor")
    if "cursor" in value and (
        not isinstance(cursor, str) or CURSOR_PATTERN.fullmatch(cursor) is None
    ):
        raise ValueError("Invalid diagnostics cursor")
    return limit, cursor


def query_args(query):
    if len(query) > 256:
        raise ValueError("Invalid diagnostics query")
    pairs = parse_qsl(
        query, strict_parsing=True, keep_blank_values=True, max_num_fields=2
    )
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError("Duplicate diagnostics parameters")
    if "limit" in value:
        if not re.fullmatch(r"[1-9][0-9]?", value["limit"]):
            raise ValueError("Invalid diagnostics page size")
        value["limit"] = int(value["limit"])
    return page_args(value)


def _cursor_tag(raw, token):
    return hmac.digest(bytes.fromhex(token), CURSOR_CONTEXT + raw, "sha256")[:16]


def _encode_cursor(rowid, token):
    raw = rowid.to_bytes(8, "big")
    return base64.urlsafe_b64encode(raw + _cursor_tag(raw, token)).decode("ascii")


def _decode_cursor(cursor, token):
    page_args({"cursor": cursor})
    payload = base64.urlsafe_b64decode(cursor)
    raw, tag = payload[:8], payload[8:]
    rowid = int.from_bytes(raw, "big")
    if not hmac.compare_digest(tag, _cursor_tag(raw, token)) or not 0 < rowid < 2**63:
        raise ValueError("Invalid diagnostics cursor")
    return rowid


def _uuid4(value):
    return isinstance(value, str) and UUID4_PATTERN.fullmatch(value) is not None


def _reason(row, status):
    if status == "timed_out":
        return "deadline"
    if status != "failed":
        return "none"
    if row["interrupted"]:
        return "interrupted"
    if not row["has_start"]:
        return "no_start_recorded"
    if row["nonzero_exit"]:
        return "nonzero_exit"
    return "unclassified_failure"


def snapshot(store, limit, cursor, token):
    before = _decode_cursor(cursor, token) if cursor is not None else None
    boundary = "AND jobs.rowid < ?" if before is not None else ""
    bindings = (limit + 1,) if before is None else (before, limit + 1)
    # This projection doesn't read logs, input snapshots, actor records, or
    # free-form dates. Event rows contribute only known existence flags.
    with store.connect() as db:
        rows = db.execute(
            """SELECT jobs.rowid AS sequence, jobs.id, jobs.status,
                    (
                        (jobs.started_at IS NOT NULL AND jobs.started_at <> '')
                        OR EXISTS (
                            SELECT 1 FROM job_events
                            WHERE job_id = jobs.id AND event = 'started'
                        )
                    ) AS has_start,
                    EXISTS (
                        SELECT 1 FROM job_events
                        WHERE job_id = jobs.id AND event = 'interrupted'
                    ) AS interrupted,
                    (typeof(jobs.return_code) = 'integer' AND jobs.return_code <> 0) AS nonzero_exit
                FROM jobs WHERE jobs.rowid > 0 """
            + boundary
            + " ORDER BY jobs.rowid DESC LIMIT ?",
            bindings,
        ).fetchall()

    runs = []
    for row in rows[:limit]:
        status = row["status"] if row["status"] in STATES else "other"
        runs.append(
            {
                "run_id": row["id"] if _uuid4(row["id"]) else None,
                "status": status,
                "reason": _reason(row, status),
            }
        )
    next_cursor = (
        _encode_cursor(rows[limit - 1]["sequence"], token)
        if len(rows) > limit
        else None
    )
    return {"schema_version": 1, "runs": runs, "next_cursor": next_cursor}


def validate_response(payload, limit, token):
    """Keep MCP's response boundary narrow even if its local endpoint is wrong."""
    if (
        not isinstance(payload, dict)
        or set(payload) != {"schema_version", "runs", "next_cursor"}
        or type(payload["schema_version"]) is not int
        or payload["schema_version"] != 1
        or not isinstance(payload["runs"], list)
        or len(payload["runs"]) > limit
    ):
        raise ValueError("Invalid diagnostics response")
    for run in payload["runs"]:
        if (
            not isinstance(run, dict)
            or set(run) != {"run_id", "status", "reason"}
            or (run["run_id"] is not None and not _uuid4(run["run_id"]))
            or run["status"] not in STATES
            or run["reason"] not in REASONS
        ):
            raise ValueError("Invalid diagnostics response")
    if payload["next_cursor"] is not None:
        _decode_cursor(payload["next_cursor"], token)
    return payload

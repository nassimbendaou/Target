"""Timezone-aware recurrence and durable local schedule definitions."""

import calendar
import hashlib
import json
import re
import unicodedata
import uuid
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .receipts import job_reference, receipt

MAX_SCHEDULES = 100
MAX_MONTHLY_SLOTS = 12
DEFAULT_PREVIEW_COUNT = 5
MAX_PREVIEW_COUNT = 10
COLLISION_HORIZON_SECONDS = 30 * 24 * 60 * 60
DEFAULT_JOURNAL_LIMIT = 20
MAX_JOURNAL_LIMIT = 50
JOURNAL_RETENTION = 100

# Preserve last_status for pre-existing readers while recording exactly
# which observation led to that result.
DECISION_STATUS = {
    "enqueued": "launched",
    "worker_busy": "busy",
    "maintenance_window": "maintenance",
    "before_scheduler_start": "missed",
    "past_dispatch_window": "missed",
}
POLL_SECONDS = 3
LATE_SECONDS = 30
UTC = timezone.utc
OFFSET_DATETIME = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T(?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]"
    r"(?:\.0{1,6})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)


class ScheduleConflict(ValueError):
    pass


def _integer(value, low, high):
    return type(value) is int and low <= value <= high


def _zone(key):
    if (
        not isinstance(key, str)
        or not re.fullmatch(r"[A-Za-z0-9_+-]+(?:/[A-Za-z0-9_+-]+)*", key)
        or len(key) > 80
    ):
        raise ValueError("Choose an IANA time zone, such as Europe/Paris")
    # localtime and posixrules depend on how the machine is configured.
    if key in {"localtime", "posixrules"} or key.startswith(("posix/", "right/")):
        raise ValueError("Choose an IANA time zone, such as Europe/Paris")
    try:
        return ZoneInfo(key)
    except (ValueError, ZoneInfoNotFoundError):
        raise ValueError(
            "Unknown time zone. Use an IANA name such as Europe/Paris"
        ) from None


def _validate_time(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", value
    ):
        raise ValueError("Enter a local time in HH:MM format")


def _monthly_slots(slots):
    if not isinstance(slots, list) or not 1 <= len(slots) <= MAX_MONTHLY_SLOTS:
        raise ValueError(f"Choose between 1 and {MAX_MONTHLY_SLOTS} monthly times")
    unique = set()
    for slot in slots:
        if not isinstance(slot, dict) or set(slot) != {"ordinal", "weekday", "time"}:
            raise ValueError(
                "Each monthly time needs an occurrence, weekday and local time"
            )
        ordinal, weekday, clock = slot["ordinal"], slot["weekday"], slot["time"]
        if not (
            (_integer(ordinal, 1, 4) or _integer(ordinal, -1, -1))
            and _integer(weekday, 1, 7)
        ):
            raise ValueError("Choose the first, second, third, fourth, or last weekday")
        _validate_time(clock)
        unique.add((ordinal, weekday, clock))
    return [
        {"ordinal": ordinal, "weekday": weekday, "time": clock}
        for ordinal, weekday, clock in sorted(
            unique, key=lambda slot: (slot[0] if slot[0] > 0 else 5, slot[1], slot[2])
        )
    ]


def validate_rule(value):
    if not isinstance(value, dict) or type(value.get("frequency")) is not str:
        raise ValueError("Choose a supported recurrence")
    frequency = value["frequency"]
    core = {"frequency", "timezone"}
    if frequency == "monthly_weekday":
        if set(value) == core | {"ordinal", "weekday", "time"}:
            # Existing records and clients still speak the single-row shape.
            _monthly_slots(
                [{key: value[key] for key in ("ordinal", "weekday", "time")}]
            )
            _zone(value["timezone"])
            return value
        if set(value) == core | {"slots"}:
            slots = _monthly_slots(value["slots"])
            _zone(value["timezone"])
            return {**value, "slots": slots}
        raise ValueError("Recurrence fields do not match the selected frequency")

    extra = {"daily": set(), "weekly": {"weekdays"}, "monthly_date": {"day"}}
    if frequency not in extra or set(value) != core | {"time"} | extra[frequency]:
        raise ValueError("Recurrence fields do not match the selected frequency")
    _validate_time(value["time"])
    _zone(value["timezone"])
    if frequency == "weekly":
        days = value["weekdays"]
        if (
            not isinstance(days, list)
            or not 1 <= len(days) <= 7
            or not all(_integer(day, 1, 7) for day in days)
            or len(set(days)) != len(days)
        ):
            raise ValueError("Choose one or more distinct weekdays")
        value = {**value, "weekdays": sorted(days)}
    elif frequency == "monthly_date" and not _integer(value["day"], 1, 31):
        raise ValueError("Choose a day from 1 to 31")
    return value


def _canonical_rule(rule):
    rule = validate_rule(rule)
    if rule["frequency"] == "monthly_weekday" and "slots" not in rule:
        return {
            "frequency": "monthly_weekday",
            "timezone": rule["timezone"],
            "slots": [{key: rule[key] for key in ("ordinal", "weekday", "time")}],
        }
    return rule


def _matches_ordinal(day, ordinal, weekday):
    if day.isoweekday() != weekday:
        return False
    if ordinal == -1:
        return day.day + 7 > calendar.monthrange(day.year, day.month)[1]
    return (day.day - 1) // 7 + 1 == ordinal


def _clocks_for_date(day, rule):
    frequency = rule["frequency"]
    if frequency == "monthly_weekday":
        # Different rules can resolve to the same date and time: fourth and
        # last Tuesday overlap in some months. An instant is due only once.
        return sorted(
            {
                slot["time"]
                for slot in rule["slots"]
                if _matches_ordinal(day, slot["ordinal"], slot["weekday"])
            }
        )
    if (
        frequency == "daily"
        or (frequency == "weekly" and day.isoweekday() in rule["weekdays"])
        or (frequency == "monthly_date" and day.day == rule["day"])
    ):
        return [rule["time"]]
    return []


def _instants_for_date(date, rule, zone):
    for clock in _clocks_for_date(date, rule):
        wall = datetime.combine(date, time.fromisoformat(clock))
        instant = wall.replace(tzinfo=zone, fold=0).astimezone(UTC)
        if instant.astimezone(zone).replace(tzinfo=None) == wall:
            yield int(instant.timestamp())


def next_after(rule, after):
    """First matching instant strictly after Unix time, without catch-up."""
    rule = _canonical_rule(rule)
    zone = _zone(rule["timezone"])
    day = datetime.fromtimestamp(after, zone).date()
    # Scan civil dates, not seconds. Even monthly day 31 cannot wait a year.
    for offset in range(370):
        date = day + timedelta(days=offset)
        for instant in _instants_for_date(date, rule, zone):
            if instant > after:
                return instant
    raise ValueError("No matching date could be found for this recurrence")


def iso(epoch):
    return datetime.fromtimestamp(epoch, UTC).isoformat() if epoch is not None else None


def _maintenance_time(value):
    if (
        not isinstance(value, str)
        or not OFFSET_DATETIME.fullmatch(value)
        or value.endswith("-00:00")
    ):
        raise ValueError("Maintenance times need whole seconds and a UTC offset or Z")
    try:
        return datetime.fromisoformat(value).astimezone(UTC)
    except (ValueError, OverflowError):
        raise ValueError(
            "Maintenance times must be valid calendar timestamps"
        ) from None


def validate_maintenance(value):
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != {"starts_at", "ends_at"}:
        raise ValueError("Maintenance needs a start and an end")
    starts_at = _maintenance_time(value["starts_at"])
    ends_at = _maintenance_time(value["ends_at"])
    if starts_at >= ends_at:
        raise ValueError("Maintenance must end after it starts")
    return {"starts_at": starts_at.isoformat(), "ends_at": ends_at.isoformat()}


def in_maintenance(maintenance, occurrence):
    if maintenance is None:
        return False
    due = datetime.fromtimestamp(occurrence, UTC)
    return (
        datetime.fromisoformat(maintenance["starts_at"])
        <= due
        < datetime.fromisoformat(maintenance["ends_at"])
    )


def preview_dates(rule, instant, count, state="draft", floor=None, maintenance=None):
    if not _integer(count, 1, MAX_PREVIEW_COUNT):
        raise ValueError(f"Preview count must be between 1 and {MAX_PREVIEW_COUNT}")
    cursor = max(instant, floor) if floor is not None else instant
    occurrences = []
    maintenance_occurrences = []
    for _ in range(count):
        cursor = next_after(rule, cursor)
        date = iso(cursor)
        occurrences.append(date)
        if in_maintenance(maintenance, cursor):
            maintenance_occurrences.append(date)
    return {
        "as_of": iso(instant),
        "state": state,
        "occurrences": occurrences,
        "maintenance": maintenance,
        "maintenance_occurrences": maintenance_occurrences,
        "collisions": [],
    }


def draft_preview(payload, instant, floor=None):
    if (
        not isinstance(payload, dict)
        or "rule" not in payload
        or set(payload)
        - {
            "rule",
            "count",
            "maintenance",
            "schedule_id",
            "enabled",
            "template_id",
            "version",
        }
    ):
        raise ValueError("Expected schedule preview fields")
    if "schedule_id" in payload and (
        not isinstance(payload["schedule_id"], str)
        or not re.fullmatch(
            r"schedule-[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}",
            payload["schedule_id"],
        )
    ):
        raise ValueError("Invalid schedule ID")
    if "version" in payload and (
        "schedule_id" not in payload
        or "template_id" not in payload
        or not _integer(payload["version"], 1, 2**53 - 1)
    ):
        raise ValueError("Comparison needs a schedule, template and version")
    if "enabled" in payload and type(payload["enabled"]) is not bool:
        raise ValueError("Choose whether the schedule is enabled")
    if "template_id" in payload and (
        not isinstance(payload["template_id"], str)
        or not 1 <= len(payload["template_id"]) <= 80
    ):
        raise ValueError("Choose an approved template")
    return preview_dates(
        payload["rule"],
        instant,
        payload.get("count", DEFAULT_PREVIEW_COUNT),
        floor=floor,
        maintenance=validate_maintenance(payload.get("maintenance")),
    )


def _comparison_slots(rule, state, maintenance, instant, until, floor):
    slots = set()
    if state == "enabled":
        cursor = max(instant, floor) if floor is not None else instant
        while (cursor := next_after(rule, cursor)) <= until:
            if not in_maintenance(maintenance, cursor):
                slots.add(cursor)
    return slots


def _comparison_side(rule, state, slots):
    ordered = sorted(slots)
    gap = max(zip(ordered, ordered[1:]), key=lambda p: p[1] - p[0], default=None)
    return {
        "timezone": rule["timezone"],
        "state": state,
        "longest_gap": {
            "starts_at": iso(gap[0]),
            "ends_at": iso(gap[1]),
            "seconds": gap[1] - gap[0],
        }
        if gap
        else None,
    }


def _comparison_changes(slots, other, other_state, other_rule, other_maintenance):
    zone = _zone(other_rule["timezone"])
    changes = []
    for due in sorted(slots - other):
        if other_state != "enabled":
            reason = "schedule_paused" if other_state == "paused" else "review_required"
        elif in_maintenance(other_maintenance, due) and due in _instants_for_date(
            datetime.fromtimestamp(due, zone).date(), other_rule, zone
        ):
            reason = "maintenance"
        else:
            reason = "schedule_changed"
        changes.append({"scheduled_for": iso(due), "reason": reason})
    return changes


def execution_revision(template):
    # A title/description/group rename is harmless. Changes to executable bytes
    # or the execution target need renewed approval by the schedule owner.
    context = {
        key: template[key]
        for key in (
            "playbook",
            "inventory",
            "target_group",
            "target_hosts",
            "source_hashes",
        )
    }
    return hashlib.sha256(json.dumps(context, sort_keys=True).encode()).hexdigest()


class ScheduleStore:
    def __init__(self, store, resolve):
        self.store = store
        self.resolve = resolve
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS schedules (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                template_id TEXT NOT NULL,
                template_name TEXT NOT NULL,
                spec TEXT NOT NULL,
                approved_revision TEXT NOT NULL,
                enabled INTEGER NOT NULL,
                next_run_at INTEGER,
                version INTEGER NOT NULL,
                pause_reason TEXT,
                last_status TEXT,
                last_occurrence INTEGER,
                last_job_id TEXT,
                maintenance TEXT
            )""")
            if "maintenance" not in {
                column["name"] for column in db.execute("PRAGMA table_info(schedules)")
            }:
                db.execute("ALTER TABLE schedules ADD COLUMN maintenance TEXT")
            db.execute(
                "CREATE INDEX IF NOT EXISTS schedules_due ON schedules(enabled, next_run_at, id)"
            )

            db.execute("""CREATE TABLE IF NOT EXISTS schedule_journal (
                schedule_id TEXT NOT NULL,
                scheduled_for INTEGER NOT NULL,
                recorded_at INTEGER NOT NULL,
                decision TEXT NOT NULL,
                job_id TEXT,
                PRIMARY KEY (schedule_id, scheduled_for)
            )""")

    @staticmethod
    def maintenance(row):
        return (
            json.loads(row["maintenance"]) if row["maintenance"] is not None else None
        )

    @staticmethod
    def _public(row):
        return {
            "id": row["id"],
            "name": row["name"],
            "template_id": row["template_id"],
            "template_name": row["template_name"],
            "rule": json.loads(row["spec"]),
            "maintenance": ScheduleStore.maintenance(row),
            "enabled": bool(row["enabled"]),
            "next_run_at": iso(row["next_run_at"]),
            "version": row["version"],
            "pause_reason": row["pause_reason"],
            "last_status": row["last_status"],
            "last_occurrence_at": iso(row["last_occurrence"]),
            "last_job_id": row["last_job_id"],
        }

    def list(self):
        with self.store.connect() as db:
            return [
                self._public(row)
                for row in db.execute(
                    "SELECT * FROM schedules ORDER BY next_run_at IS NULL, next_run_at, name COLLATE NOCASE"
                )
            ]

    def _get(self, db, schedule_id):
        row = db.execute(
            "SELECT * FROM schedules WHERE id = ?", (schedule_id,)
        ).fetchone()
        if row is None:
            raise KeyError(schedule_id)
        return row

    def _current_revision(self, db, template_id):
        try:
            template, _ = self.resolve(db, template_id)
        except (KeyError, ValueError):
            return None
        return execution_revision(template)

    @staticmethod
    def _set_collision_coverage(preview, status, horizon=None, checked=()):
        preview["collision_coverage"] = {
            "status": status,
            "horizon_end": iso(horizon),
            "checked_occurrences": list(checked),
        }
        return preview

    def _with_collisions(self, db, preview, instant, schedule_id):
        blocked = set(preview["maintenance_occurrences"])
        horizon = instant + COLLISION_HORIZON_SECONDS
        overlaps = {}
        for date in preview["occurrences"]:
            due = int(datetime.fromisoformat(date).timestamp())
            if date not in blocked and due <= horizon:
                overlaps[due] = {"scheduled_for": date, "schedules": []}
        # The horizon alone cannot establish whether a displayed occurrence
        # was offered to the radar (for example during maintenance).
        self._set_collision_coverage(
            preview,
            "available",
            horizon,
            (v["scheduled_for"] for v in overlaps.values()),
        )
        if not overlaps:
            return preview

        revisions = {}
        rows = db.execute(
            """SELECT * FROM schedules
               WHERE enabled = 1 AND pause_reason IS NULL AND id IS NOT ?
                 AND next_run_at <= ?
               ORDER BY name COLLATE NOCASE, id""",
            (schedule_id, max(overlaps)),
        )
        for row in rows:
            try:
                rule = _canonical_rule(json.loads(row["spec"]))
                zone = _zone(rule["timezone"])
                maintenance = validate_maintenance(self.maintenance(row))
            except (ValueError, KeyError, TypeError):
                # Old persisted definitions can lose their zone after a
                # tzdata update. They cannot dispatch, nor block other previews.
                continue
            matches = []
            for due in overlaps:
                if (
                    due < row["next_run_at"]
                    or (
                        row["last_occurrence"] is not None
                        and due <= row["last_occurrence"]
                    )
                    or in_maintenance(maintenance, due)
                ):
                    continue
                local_date = datetime.fromtimestamp(due, zone).date()
                if due in _instants_for_date(local_date, rule, zone):
                    matches.append(due)
            if not matches:
                continue
            template_id = row["template_id"]
            if template_id not in revisions:
                revisions[template_id] = self._current_revision(db, template_id)
            if revisions[template_id] != row["approved_revision"]:
                continue
            for due in matches:
                overlaps[due]["schedules"].append(
                    {"id": row["id"], "name": row["name"], "timezone": rule["timezone"]}
                )
        preview["collisions"] = [
            entry for entry in overlaps.values() if entry["schedules"]
        ]
        return preview

    def preview(self, schedule_id, instant, count):
        with self.store.connect() as db:
            db.execute("BEGIN")
            row = self._get(db, schedule_id)
            if row["pause_reason"] or (
                row["enabled"]
                and (
                    row["next_run_at"] is None
                    or self._current_revision(db, row["template_id"])
                    != row["approved_revision"]
                )
            ):
                state = "review_required"
            else:
                state = "enabled" if row["enabled"] else "paused"
            floor = row["last_occurrence"]
            if state == "enabled":
                # Honor a future durable cursor, even when the clock rolled back.
                existing = row["next_run_at"] - 1
                floor = max(floor, existing) if floor is not None else existing
            preview = preview_dates(
                json.loads(row["spec"]),
                instant,
                count,
                state,
                floor,
                self.maintenance(row),
            )
            if state != "enabled":
                return self._set_collision_coverage(preview, "not_applicable")
            return self._with_collisions(db, preview, instant, schedule_id)

    def _compare_draft(self, db, row, payload, instant, revision, draft_floor):
        if row["version"] != payload["version"]:
            raise ScheduleConflict("This schedule changed. Refresh and reopen it.")
        saved_rule = _canonical_rule(json.loads(row["spec"]))
        draft_rule = _canonical_rule(payload["rule"])
        saved_maintenance = self.maintenance(row)
        draft_maintenance = validate_maintenance(
            payload.get("maintenance", saved_maintenance)
        )
        enabled = payload.get("enabled", True)
        if row["pause_reason"] or (
            row["enabled"]
            and (
                row["next_run_at"] is None
                or self._current_revision(db, row["template_id"])
                != row["approved_revision"]
            )
        ):
            saved_state = "review_required"
        else:
            saved_state = "enabled" if row["enabled"] else "paused"
        draft_state = (
            "review_required"
            if revision is None
            else ("enabled" if enabled else "paused")
        )
        saved_floor = row["last_occurrence"]
        if saved_state == "enabled":
            cursor_floor = row["next_run_at"] - 1
            saved_floor = (
                max(saved_floor, cursor_floor)
                if saved_floor is not None
                else cursor_floor
            )
        until = instant + 30 * 24 * 60 * 60
        saved_slots = _comparison_slots(
            saved_rule, saved_state, saved_maintenance, instant, until, saved_floor
        )
        draft_slots = _comparison_slots(
            draft_rule, draft_state, draft_maintenance, instant, until, draft_floor
        )
        return {
            "as_of": iso(instant),
            "until": iso(until),
            "saved": _comparison_side(saved_rule, saved_state, saved_slots),
            "draft": _comparison_side(draft_rule, draft_state, draft_slots),
            "added": _comparison_changes(
                draft_slots, saved_slots, saved_state, saved_rule, saved_maintenance
            ),
            "removed": _comparison_changes(
                saved_slots, draft_slots, draft_state, draft_rule, draft_maintenance
            ),
        }

    def preview_draft(self, payload, instant):
        preview = draft_preview(payload, instant)
        if "version" not in payload and not payload.get("enabled", True):
            return self._set_collision_coverage(preview, "not_applicable")
        schedule_id = payload.get("schedule_id")
        with self.store.connect() as db:
            db.execute("BEGIN")
            revision = (
                self._current_revision(db, payload["template_id"])
                if "template_id" in payload
                else None
            )
            if (
                "version" not in payload
                and "template_id" in payload
                and revision is None
            ):
                return self._set_collision_coverage(preview, "unavailable")
            if schedule_id is not None:
                row = db.execute(
                    "SELECT * FROM schedules WHERE id = ?", (schedule_id,)
                ).fetchone()
                if "version" in payload and row is None:
                    raise KeyError(schedule_id)
                if row is not None:
                    floor = row["last_occurrence"]
                    if (
                        row["enabled"]
                        and not row["pause_reason"]
                        and row["next_run_at"] is not None
                        and row["template_id"] == payload.get("template_id")
                        and row["approved_revision"] == revision
                        and _canonical_rule(payload["rule"])
                        == _canonical_rule(json.loads(row["spec"]))
                    ):
                        # An unchanged cadence keeps its saved cursor, as an edit does.
                        existing = row["next_run_at"] - 1
                        floor = max(floor, existing) if floor is not None else existing
                    if "version" in payload and "maintenance" not in payload:
                        payload = dict(payload, maintenance=self.maintenance(row))
                        preview = draft_preview(payload, instant, floor)
                    elif floor is not None and floor > instant:
                        preview = draft_preview(payload, instant, floor)
                    if "version" in payload:
                        preview["comparison"] = self._compare_draft(
                            db, row, payload, instant, revision, floor
                        )
            if not payload.get("enabled", True):
                return self._set_collision_coverage(preview, "not_applicable")
            if "template_id" in payload and revision is None:
                return self._set_collision_coverage(preview, "unavailable")
            return self._with_collisions(db, preview, instant, schedule_id)

    @staticmethod
    def _scheduler_origin(db, schedule_id, scheduled_for, job_id):
        # Multiple journal bindings make origin ambiguous even if one row matches.
        links = db.execute(
            "SELECT 1 FROM schedule_journal WHERE job_id = ? LIMIT 2", (job_id,)
        ).fetchall()
        if len(links) != 1:
            return None
        queued = db.execute(
            """SELECT CASE WHEN length(actor) <= 4096 THEN actor END AS actor
               FROM job_events WHERE job_id = ? AND event = 'queued' LIMIT 2""",
            (job_id,),
        ).fetchall()
        if len(queued) != 1 or not isinstance(queued[0]["actor"], str):
            return None

        def unique(pairs):
            obj = dict(pairs)
            if len(obj) != len(pairs):
                raise ValueError("Duplicate actor field")
            return obj

        try:
            actor = json.loads(queued[0]["actor"], object_pairs_hook=unique)
        except (ValueError, RecursionError):
            return None
        if (
            not isinstance(actor, dict)
            or set(actor)
            != {"issuer", "kind", "sub", "name", "schedule_name", "scheduled_for"}
            or not all(isinstance(value, str) for value in actor.values())
            or actor["issuer"] != "target:local-scheduler"
            or actor["kind"] != "system"
            or actor["sub"] != schedule_id
            or actor["scheduled_for"] != scheduled_for
            or not 1 <= len(actor["schedule_name"]) <= 80
        ):
            return None
        return "scheduler"

    def occurrence_origin(self, schedule_id, scheduled_for):
        """Project scheduler origin without exposing the stored actor."""
        return self._occurrence_evidence(schedule_id, scheduled_for, origin=True)

    def occurrence_start(self, schedule_id, scheduled_for):
        """Return at most one stored start ID for this exact occurrence."""
        return self._occurrence_evidence(schedule_id, scheduled_for, origin=False)

    def _occurrence_evidence(self, schedule_id, scheduled_for, *, origin):
        if len(scheduled_for) != 25 or not scheduled_for.endswith("+00:00"):
            raise ValueError("Invalid occurrence")
        try:
            due = int(datetime.fromisoformat(scheduled_for).timestamp())
            if iso(due) != scheduled_for:
                raise ValueError("Invalid occurrence")
        except (OverflowError, OSError, ValueError):
            raise ValueError("Invalid occurrence") from None
        with self.store.connect() as db:
            db.execute("BEGIN")
            if (
                db.execute(
                    "SELECT 1 FROM schedules WHERE id = ?", (schedule_id,)
                ).fetchone()
                is None
            ):
                raise KeyError(schedule_id)
            linked = db.execute(
                """SELECT job.id FROM schedule_journal AS journal
                   JOIN jobs AS job ON job.id = journal.job_id
                   WHERE journal.schedule_id = ? AND journal.scheduled_for = ?
                     AND journal.decision = 'enqueued' LIMIT 2""",
                (schedule_id, due),
            ).fetchall()
            proof = None
            job_id = job_reference(linked[0]["id"]) if len(linked) == 1 else None
            if origin:
                if job_id:
                    proof = self._scheduler_origin(
                        db, schedule_id, scheduled_for, job_id
                    )
                return {"scheduled_for": scheduled_for, "enqueue_origin": proof}
            if job_id:
                starts = db.execute(
                    """SELECT id FROM job_events
                       WHERE job_id = ? AND event = 'started'
                       ORDER BY id LIMIT 2""",
                    (job_id,),
                ).fetchall()
                if len(starts) == 1 and 1 <= starts[0]["id"] <= 2**53 - 1:
                    proof = {"job_id": job_id, "event_id": starts[0]["id"]}
        return {"scheduled_for": scheduled_for, "started": proof}

    def journal(self, schedule_id, limit):
        if not _integer(limit, 1, MAX_JOURNAL_LIMIT):
            raise ValueError(f"Journal limit must be between 1 and {MAX_JOURNAL_LIMIT}")
        with self.store.connect() as db:
            db.execute("BEGIN")
            self._get(db, schedule_id)
            rows = db.execute(
                """SELECT journal.scheduled_for, journal.recorded_at,
                          journal.decision, journal.job_id, job.status AS job_status,
                          job.template AS job_template,
                          inputs.job_id IS NOT NULL AS has_snapshot
                   FROM schedule_journal AS journal
                   LEFT JOIN jobs AS job
                          ON journal.decision = 'enqueued' AND job.id = journal.job_id
                   LEFT JOIN job_inputs AS inputs ON inputs.job_id = job.id
                   WHERE journal.schedule_id = ?
                   ORDER BY journal.scheduled_for DESC LIMIT ?""",
                (schedule_id, limit),
            ).fetchall()

        entries = []
        for row in rows:
            decision = row["decision"]
            job_id = job_reference(row["job_id"]) if decision == "enqueued" else None
            entries.append(
                {
                    "scheduled_for": iso(row["scheduled_for"]),
                    "recorded_at": iso(row["recorded_at"]),
                    "decision": decision if decision in DECISION_STATUS else "unknown",
                    "job_id": job_id,
                    "receipt": receipt(job_id, row),
                }
            )
        return {"entries": entries}

    @staticmethod
    def block_template(db, template_id, archived):
        reason = (
            "Template archived. Select another approved template."
            if archived
            else ("Template inputs changed. Review and re-enable this schedule.")
        )
        db.execute(
            """UPDATE schedules SET enabled = 0, next_run_at = NULL, pause_reason = ?, version = version + 1
               WHERE template_id = ? AND (enabled = 1 OR pause_reason IS NOT ?)""",
            (reason, template_id, reason),
        )

    def save(self, payload, schedule_id, operation, instant, resolve):
        fields = (
            {"name", "template_id", "rule", "enabled"}
            if operation in {"create", "update"}
            else set()
        )
        if operation != "create":
            fields.add("version")
        optional = {"maintenance"} if operation in {"create", "update"} else set()
        if (
            not isinstance(payload, dict)
            or not fields <= set(payload)
            or set(payload) - fields - optional
        ):
            raise ValueError(
                "Only schedule fields and the expected version are accepted"
            )
        if "version" in payload and not _integer(payload["version"], 1, 2**53 - 1):
            raise ValueError("Invalid schedule version")
        if operation in {"create", "update"}:
            name = payload["name"]
            template_id = payload["template_id"]
            if not isinstance(name, str):
                raise ValueError("Enter a schedule name")
            name = unicodedata.normalize("NFC", name).strip()
            if not 1 <= len(name) <= 80 or any(
                unicodedata.category(char) in {"Cc", "Cs"} for char in name
            ):
                raise ValueError("Enter a schedule name up to 80 characters")
            if not isinstance(template_id, str) or not 1 <= len(template_id) <= 80:
                raise ValueError("Choose an approved template")
            if type(payload["enabled"]) is not bool:
                raise ValueError("Choose whether the schedule is enabled")
            rule = validate_rule(payload["rule"])
        if "maintenance" in payload:
            maintenance = validate_maintenance(payload["maintenance"])
            maintenance_json = (
                json.dumps(maintenance) if maintenance is not None else None
            )
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if operation == "create":
                if (
                    db.execute("SELECT COUNT(*) FROM schedules").fetchone()[0]
                    >= MAX_SCHEDULES
                ):
                    raise ScheduleConflict("The local schedule limit is 100")
                current = None
                schedule_id = f"schedule-{uuid.uuid4()}"
            else:
                current = self._get(db, schedule_id)
                if current["version"] != payload["version"]:
                    raise ScheduleConflict(
                        "This schedule changed. Refresh and reopen it."
                    )
                if operation == "remove":
                    db.execute(
                        "DELETE FROM schedule_journal WHERE schedule_id = ?",
                        (schedule_id,),
                    )
                    db.execute("DELETE FROM schedules WHERE id = ?", (schedule_id,))
                    return {"id": schedule_id, "removed": True}
                if operation == "pause":
                    if not current["enabled"]:
                        return self._public(current)
                    db.execute(
                        """UPDATE schedules SET enabled = 0, next_run_at = NULL, version = version + 1 WHERE id = ?""",
                        (schedule_id,),
                    )
                    return self._public(self._get(db, schedule_id))
                if operation == "resume":
                    if current["enabled"]:
                        return self._public(current)
                    if current["pause_reason"]:
                        raise ScheduleConflict(
                            "Review and save the schedule before re-enabling it"
                        )
                    template_id, name = current["template_id"], current["name"]
                    rule = json.loads(current["spec"])
            try:
                template, _ = resolve(db, template_id)
            except (KeyError, ValueError):
                raise ValueError("Choose an approved, non-archived template") from None
            revision = execution_revision(template)
            if operation == "resume" and current["approved_revision"] != revision:
                raise ScheduleConflict(
                    "Template inputs changed. Review and save the schedule first."
                )
            enabled = operation == "resume" or payload["enabled"]
            after = (
                max(instant, current["last_occurrence"] or 0) if current else instant
            )
            next_run = next_after(rule, after) if enabled else None
            if (
                current
                and operation == "update"
                and enabled
                and current["enabled"]
                and not current["pause_reason"]
                and template_id == current["template_id"]
                and revision == current["approved_revision"]
                and _canonical_rule(rule)
                == _canonical_rule(json.loads(current["spec"]))
            ):
                # Metadata and maintenance edits must not consume a due occurrence.
                next_run = current["next_run_at"]
            values = (
                name,
                template_id,
                template["name"],
                json.dumps(rule),
                revision,
                int(enabled),
                next_run,
                maintenance_json
                if "maintenance" in payload
                else (current["maintenance"] if current else None),
            )
            if current is None:
                db.execute(
                    """INSERT INTO schedules(name, template_id, template_name, spec, approved_revision, enabled, next_run_at, maintenance, version, id)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?)""",
                    (*values, schedule_id),
                )
            else:
                db.execute(
                    """UPDATE schedules SET name = ?, template_id = ?, template_name = ?, spec = ?, approved_revision = ?,
                       enabled = ?, next_run_at = ?, maintenance = ?, pause_reason = NULL, version = version + 1 WHERE id = ?""",
                    (*values, schedule_id),
                )
            return self._public(self._get(db, schedule_id))

    def due(self, db, instant, check_all):
        if check_all:
            return db.execute(
                "SELECT * FROM schedules WHERE enabled = 1 ORDER BY next_run_at, id"
            ).fetchall()
        return db.execute(
            "SELECT * FROM schedules WHERE enabled = 1 AND next_run_at <= ? ORDER BY next_run_at, id",
            (instant,),
        ).fetchall()

    @staticmethod
    def block(db, row, reason):
        db.execute(
            """UPDATE schedules SET enabled = 0, next_run_at = NULL, pause_reason = ?, version = version + 1 WHERE id = ?""",
            (reason, row["id"]),
        )

    @staticmethod
    def record(db, row, following, decision, instant, job_id=None):
        due = row["next_run_at"]
        schedule_id = row["id"]
        db.execute(
            """UPDATE schedules SET next_run_at = ?, last_occurrence = ?, last_status = ?, last_job_id = ? WHERE id = ?""",
            (following, due, DECISION_STATUS[decision], job_id, schedule_id),
        )
        db.execute(
            """INSERT INTO schedule_journal(schedule_id, scheduled_for, recorded_at, decision, job_id)
               VALUES (?, ?, ?, ?, ?)""",
            (schedule_id, due, int(instant), decision, job_id),
        )
        db.execute(
            """DELETE FROM schedule_journal WHERE schedule_id = ? AND scheduled_for < (
                   SELECT scheduled_for FROM schedule_journal WHERE schedule_id = ?
                   ORDER BY scheduled_for DESC LIMIT 1 OFFSET ?
               )""",
            (schedule_id, schedule_id, JOURNAL_RETENTION - 1),
        )

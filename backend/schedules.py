"""Timezone-aware recurrence and durable local schedule definitions."""

import calendar
import hashlib
import json
import re
import unicodedata
import uuid
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

MAX_SCHEDULES = 100
MAX_MONTHLY_SLOTS = 12
POLL_SECONDS = 3
LATE_SECONDS = 30
UTC = timezone.utc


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


def next_after(rule, after):
    """First matching instant strictly after Unix time, without catch-up."""
    rule = _canonical_rule(rule)
    zone = _zone(rule["timezone"])
    day = datetime.fromtimestamp(after, zone).date()
    # Scan civil dates, not seconds. Even monthly day 31 cannot wait a year.
    for offset in range(370):
        date = day + timedelta(days=offset)
        for clock in _clocks_for_date(date, rule):
            wall = datetime.combine(date, time.fromisoformat(clock))
            instant = wall.replace(tzinfo=zone, fold=0).astimezone(UTC)
            if instant.astimezone(zone).replace(tzinfo=None) != wall:
                continue  # Nonexistent local minute; do not silently shift it.
            if instant.timestamp() > after:
                return int(instant.timestamp())
    raise ValueError("No matching date could be found for this recurrence")


def iso(epoch):
    return datetime.fromtimestamp(epoch, UTC).isoformat() if epoch is not None else None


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
    def __init__(self, store):
        self.store = store
        with self.store.connect() as db:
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
                last_job_id TEXT
            )""")
            db.execute(
                "CREATE INDEX IF NOT EXISTS schedules_due ON schedules(enabled, next_run_at, id)"
            )

    @staticmethod
    def _public(row):
        return {
            "id": row["id"],
            "name": row["name"],
            "template_id": row["template_id"],
            "template_name": row["template_name"],
            "rule": json.loads(row["spec"]),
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
        if not isinstance(payload, dict) or set(payload) != fields:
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
                # A title-only edit must not consume a due occurrence.
                next_run = current["next_run_at"]
            values = (
                name,
                template_id,
                template["name"],
                json.dumps(rule),
                revision,
                int(enabled),
                next_run,
            )
            if current is None:
                db.execute(
                    """INSERT INTO schedules(name, template_id, template_name, spec, approved_revision, enabled, next_run_at, version, id)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)""",
                    (*values, schedule_id),
                )
            else:
                db.execute(
                    """UPDATE schedules SET name = ?, template_id = ?, template_name = ?, spec = ?, approved_revision = ?,
                       enabled = ?, next_run_at = ?, pause_reason = NULL, version = version + 1 WHERE id = ?""",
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
    def record(db, row, following, status, job_id=None):
        db.execute(
            """UPDATE schedules SET next_run_at = ?, last_occurrence = ?, last_status = ?, last_job_id = ? WHERE id = ?""",
            (following, row["next_run_at"], status, job_id, row["id"]),
        )

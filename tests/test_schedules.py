"""Calendar edges, local dispatch durability, and schedule route permissions."""

import http.client
import json
import shutil
import sqlite3
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from backend.api import make_handler
from backend.auth import AuthManager, ISSUER, SESSION_COOKIE
from backend.catalog import JobCatalog
from backend.jobs import TargetApp
from backend.schedules import ScheduleConflict, iso, next_after, validate_rule


def epoch(value):
    return int(datetime.fromisoformat(value + "+00:00").timestamp())


def rule(frequency="daily", zone="UTC", hour="09:00", **extra):
    return {"frequency": frequency, "timezone": zone, "time": hour, **extra}


def payload(**changes):
    return {
        "name": "Local check",
        "template_id": "local-smoke",
        "enabled": True,
        "rule": rule(),
        **changes,
    }


class CalendarTest(unittest.TestCase):
    def assert_next(self, recurrence, after, expected):
        self.assertEqual(
            next_after(validate_rule(recurrence), epoch(after)), epoch(expected)
        )

    def test_daily_wall_clock_changes_utc_when_paris_changes_clocks(self):
        recurrence = rule(zone="Europe/Paris")
        self.assert_next(recurrence, "2026-03-28T07:59", "2026-03-28T08:00")
        self.assert_next(recurrence, "2026-03-28T08:00", "2026-03-29T07:00")

    def test_gap_is_skipped_and_ambiguous_time_uses_first_occurrence_only(self):
        recurrence = rule(zone="Europe/Paris", hour="02:30")
        self.assert_next(recurrence, "2026-03-28T23:00", "2026-03-30T00:30")
        self.assert_next(recurrence, "2026-10-24T23:00", "2026-10-25T00:30")
        self.assert_next(recurrence, "2026-10-25T00:30", "2026-10-26T01:30")
        self.assert_next(recurrence, "2026-10-25T01:00", "2026-10-26T01:30")

    def test_weekly_multiple_weekdays_and_monthly_short_months(self):
        self.assert_next(
            rule("weekly", weekdays=[4, 1]), "2026-04-06T09:00", "2026-04-09T09:00"
        )
        self.assert_next(
            rule("weekly", weekdays=[4, 1]), "2026-04-09T09:00", "2026-04-13T09:00"
        )
        self.assert_next(
            rule("monthly_date", day=31), "2026-01-31T09:00", "2026-03-31T09:00"
        )
        self.assert_next(
            rule("monthly_date", day=29), "2028-01-29T09:00", "2028-02-29T09:00"
        )

    def test_first_second_fourth_and_last_weekday(self):
        for ordinal, expected in [(1, 6), (2, 13), (4, 27), (-1, 27)]:
            with self.subTest(ordinal=ordinal):
                self.assert_next(
                    rule("monthly_weekday", ordinal=ordinal, weekday=1),
                    "2026-04-01T00:00",
                    f"2026-04-{expected:02d}T09:00",
                )

    def test_invalid_frequencies_offsets_extra_fields_and_values(self):
        invalid = [
            rule("cron"),
            rule(hour="25:10"),
            rule(zone="localtime"),
            rule(zone="../UTC"),
            rule(zone="Europe/Not_A_Zone"),
            rule("weekly", weekdays=[]),
            rule("weekly", weekdays=[1, 1]),
            rule("weekly", weekdays=[True]),
            rule("monthly_date", day=0),
            rule("monthly_weekday", weekday=1, ordinal=5),
            rule() | {"command": "ignored"},
        ]
        for value in invalid:
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_rule(value)


class DispatchTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = JobCatalog(shutil.which("ansible-inventory"))

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.database = Path(temp.name) / "target.sqlite3"
        self.app = TargetApp(
            self.database, shutil.which("ansible-playbook"), self.catalog
        )
        self.addCleanup(self.app.close)
        self.due = epoch("2026-04-06T09:00")

    def save(self, data=None, id=None, operation="create", instant=None):
        return self.app.schedules.save(
            payload() if data is None else data,
            id,
            operation,
            self.due - 60 if instant is None else instant,
            self.app._resolve_template,
        )

    def by_id(self, id, app=None):
        return next(
            item for item in (app or self.app).schedules.list() if item["id"] == id
        )

    def test_atomic_occurrence_is_not_replayed_across_threads_or_restart(self):
        schedule = self.save()
        with patch.object(self.app, "_start_job") as dispatch:
            with ThreadPoolExecutor(max_workers=4) as pool:
                for _ in pool.map(
                    lambda _: self.app.tick_schedules(self.due + 2, self.due - 60),
                    range(8),
                ):
                    pass
            dispatch.assert_called_once()
        job = self.app.jobs()[0]
        self.assertEqual(job["status"], "queued")
        actor = job["events"][0]["actor"]
        self.assertEqual(actor["kind"], "system")
        self.assertEqual(actor["issuer"], "target:local-scheduler")
        self.assertEqual(actor["sub"], schedule["id"])
        self.assertEqual(actor["scheduled_for"], iso(self.due))
        restarted = TargetApp(self.database, self.app.ansible_bin, self.catalog)
        with patch.object(restarted, "_start_job") as dispatch:
            restarted.tick_schedules(self.due + 5, self.due - 2)
            dispatch.assert_not_called()
        self.assertEqual(len(restarted.jobs()), 1)
        self.assertEqual(restarted.jobs()[0]["events"][-1]["event"], "interrupted")
        self.assertEqual(
            self.by_id(schedule["id"], restarted)["last_job_id"], job["id"]
        )

    def test_enqueue_failure_rolls_back_both_job_and_occurrence(self):
        schedule = self.save()
        with patch(
            "backend.jobs.record_event",
            side_effect=sqlite3.OperationalError("test rollback"),
        ):
            with self.assertRaises(sqlite3.OperationalError):
                self.app.tick_schedules(self.due, self.due - 60)
        self.assertEqual(self.app.jobs(), [])
        self.assertEqual(self.by_id(schedule["id"])["next_run_at"], iso(self.due))
        self.assertIsNone(self.by_id(schedule["id"])["last_status"])

    def test_busy_and_simultaneous_schedules_do_not_create_a_queue(self):
        first = self.save()
        second = self.save(payload(name="Second check"))
        with patch.object(self.app, "_start_job") as dispatch:
            self.app.tick_schedules(self.due + 1, self.due - 60)
            dispatch.assert_called_once()
        states = {
            self.by_id(first["id"])["last_status"],
            self.by_id(second["id"])["last_status"],
        }
        self.assertEqual(states, {"launched", "busy"})
        self.assertEqual(len(self.app.jobs()), 1)
        self.assertEqual(self.by_id(first["id"])["next_run_at"], iso(self.due + 86400))
        self.assertEqual(self.by_id(second["id"])["next_run_at"], iso(self.due + 86400))

    def test_offline_or_late_occurrences_advance_without_replay(self):
        for start, lag in [
            (self.due + 1, 4),
            (self.due - 60, 35),
            (self.due - 60, 7 * 86400),
        ]:
            schedule = self.save(payload(name=f"Missed {lag}"))
            with patch.object(self.app, "_start_job") as dispatch:
                self.app.tick_schedules(self.due + lag, start)
                dispatch.assert_not_called()
            item = self.by_id(schedule["id"])
            self.assertEqual(item["last_status"], "missed")
            self.assertGreater(
                datetime.fromisoformat(item["next_run_at"]).timestamp(), self.due + lag
            )
            self.save({"version": schedule["version"]}, schedule["id"], "remove")
        self.assertEqual(self.app.jobs(), [])

    def test_pause_resume_conflict_and_remove_do_not_retire_jobs(self):
        schedule = self.save()
        with patch.object(self.app, "_start_job"):
            self.app.tick_schedules(self.due + 1, self.due - 60)
        paused = self.save({"version": 1}, schedule["id"], "pause")
        self.assertFalse(paused["enabled"])
        self.assertIsNone(paused["next_run_at"])
        with self.assertRaises(ScheduleConflict):
            self.save({"version": 1}, schedule["id"], "resume")
        resumed = self.save(
            {"version": paused["version"]}, schedule["id"], "resume", self.due + 120
        )
        self.assertEqual(resumed["next_run_at"], iso(self.due + 86400))
        self.save({"version": resumed["version"]}, schedule["id"], "remove")
        self.assertEqual(self.app.schedules.list(), [])
        self.assertEqual(len(self.app.jobs()), 1)

    def test_metadata_edit_leaves_schedule_active_but_execution_changes_and_archive_block(
        self,
    ):
        custom = {
            "name": "Morning smoke",
            "description": "",
            "group": "Operations",
            "playbook_id": "smoke",
            "inventory_id": "local",
            "target_group": "control",
        }
        definition = self.app.templates.save(custom, "create")
        id = definition["id"]
        schedule = self.save(payload(template_id=id))
        self.app.templates.save(
            custom | {"name": "Renamed", "version": 1}, "update", id
        )
        self.assertTrue(self.by_id(schedule["id"])["enabled"])
        self.app.templates.save(
            custom | {"playbook_id": "connectivity", "version": 2}, "update", id
        )
        blocked = self.by_id(schedule["id"])
        self.assertFalse(blocked["enabled"])
        self.assertIn("inputs changed", blocked["pause_reason"])
        with self.assertRaises(ScheduleConflict):
            self.save({"version": blocked["version"]}, schedule["id"], "resume")
        approved = self.save(
            payload(template_id=id, version=blocked["version"]),
            schedule["id"],
            "update",
        )
        self.assertTrue(approved["enabled"])
        self.app.templates.save({"version": 3}, "archive", id)
        self.assertIn("archived", self.by_id(schedule["id"])["pause_reason"])

    def test_real_worker_executes_scheduled_local_playbook(self):
        schedule = self.save(payload(template_id="local-connectivity"))
        self.app.tick_schedules(self.due + 1, self.due - 60)
        job_id = self.by_id(schedule["id"])["last_job_id"]
        self.assertIsNotNone(job_id)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and not self.app.job(job_id)["finished_at"]:
            time.sleep(0.025)
        job = self.app.job(job_id)
        self.assertEqual(job["status"], "succeeded", job["output"])
        self.assertIn("Verify Python module execution", job["output"])
        self.assertEqual(job["template"]["target_hosts"], ["localhost"])

    def test_routes_allow_signed_in_reads_and_only_same_origin_admin_mutations(self):
        auth = AuthManager(self.app.store)
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.app, auth))
        thread = threading.Thread(target=server.serve_forever)
        thread.start()

        def request(method, path, role=None, csrf=True):
            headers = {
                "Content-Type": "application/json",
                "Origin": f"http://127.0.0.1:{server.server_port}",
            }
            if role:
                session, token = auth.create_session(
                    {"name": role, "sub": role, "issuer": ISSUER, "roles": [role]},
                    time.time() + 60,
                )
                headers["Cookie"] = f"{SESSION_COOKIE}={session}"
                headers["X-CSRF-Token"] = token if csrf else "wrong"
            with http_connection(server.server_port) as client:
                body = json.dumps(payload()) if method == "POST" else None
                client.request(method, path, body=body, headers=headers)
                response = client.getresponse()
                return response.status, json.loads(response.read())

        try:
            self.assertEqual(request("GET", "/api/schedules")[0], 401)
            self.assertEqual(
                request("GET", "/api/schedules", "viewer"), (200, {"schedules": []})
            )
            self.assertEqual(request("POST", "/api/schedules", "viewer")[0], 403)
            self.assertEqual(request("POST", "/api/schedules", "operator")[0], 403)
            self.assertEqual(request("POST", "/api/schedules", "admin", False)[0], 403)
            code, saved = request("POST", "/api/schedules", "admin")
            self.assertEqual(code, 201)
            self.assertTrue(saved["enabled"])
            self.assertEqual(
                request("GET", "/api/schedules", "viewer")[1]["schedules"][0]["id"],
                saved["id"],
            )
            self.assertEqual(self.app.jobs(), [])  # Saving is not a manual launch.
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)


def http_connection(port):
    from contextlib import closing

    return closing(http.client.HTTPConnection("127.0.0.1", port, timeout=5))

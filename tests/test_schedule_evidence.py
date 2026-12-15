"""Calendar previews and transactional schedule decisions on actual API routes."""

import json
import shutil
import sqlite3
import tempfile
import threading
import time
import unittest
from contextlib import closing
from datetime import datetime
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from backend.api import make_handler
from backend.auth import AuthManager, ISSUER, SESSION_COOKIE
from backend.catalog import JobCatalog
from backend.jobs import TargetApp
from backend.schedules import JOURNAL_RETENTION, draft_preview, iso, next_after


def epoch(text):
    return int(datetime.fromisoformat(text + "+00:00").timestamp())


RULE = {"frequency": "daily", "time": "09:00", "timezone": "UTC"}


class CalendarEvidenceTests(unittest.TestCase):
    def test_preview_uses_the_same_calendar_logic_across_dst_and_colliding_slots(self):
        spring = {
            "frequency": "daily",
            "time": "02:30",
            "timezone": "Europe/Paris",
        }
        at = epoch("2026-03-28T22:00")
        result = draft_preview({"rule": spring, "count": 2}, at)
        self.assertEqual(
            result,
            {
                "as_of": iso(at),
                "state": "draft",
                "maintenance": None,
                "maintenance_occurrences": [],
                "collisions": [],
                "occurrences": [
                    "2026-03-30T00:30:00+00:00",
                    "2026-03-31T00:30:00+00:00",
                ],
            },
        )
        fall = draft_preview({"rule": spring, "count": 2}, epoch("2026-10-24T22:00"))
        self.assertEqual(
            fall["occurrences"],
            ["2026-10-25T00:30:00+00:00", "2026-10-26T01:30:00+00:00"],
        )
        slots = {
            "frequency": "monthly_weekday",
            "timezone": "UTC",
            "slots": [
                {"ordinal": 4, "weekday": 4, "time": "09:00"},
                {"ordinal": -1, "weekday": 4, "time": "09:00"},
                {"ordinal": -1, "weekday": 4, "time": "10:00"},
            ],
        }
        at = epoch("2026-02-25T11:00")
        dates = draft_preview({"rule": slots, "count": 3}, at)["occurrences"]
        self.assertEqual(
            dates,
            [
                "2026-02-26T09:00:00+00:00",
                "2026-02-26T10:00:00+00:00",
                "2026-03-26T09:00:00+00:00",
            ],
        )
        for value in dates:
            at = next_after(slots, at)
            self.assertEqual(value, iso(at))

    def test_preview_rejects_bad_rules_bounds_and_launch_parameters(self):
        invalid = [
            {},
            [],
            {"rule": RULE, "count": False},
            {"rule": RULE, "count": 0},
            {"rule": RULE, "count": 11},
            {"rule": RULE, "count": 1.0},
            {"rule": RULE, "playbook_id": "local-smoke"},
            {"rule": RULE | {"timezone": "Not/IANA"}},
            {"rule": RULE | {"command": "ignored"}},
        ]
        for value in invalid:
            with self.subTest(value=value), self.assertRaises(ValueError):
                draft_preview(value, epoch("2026-04-06T08:00"))


class JournalEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = JobCatalog(shutil.which("ansible-inventory"))

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / "target.sqlite3"
        self.app = TargetApp(
            self.database, shutil.which("ansible-playbook"), self.catalog
        )
        self.addCleanup(self.app.close)
        self.due = epoch("2026-04-06T09:00")

    def save(self, data=None, id=None, operation="create", template="local-smoke"):
        if data is None:
            data = {
                "name": "Local check",
                "template_id": template,
                "enabled": True,
                "rule": RULE,
            }
        return self.app.schedules.save(
            data, id, operation, self.due - 60, self.app._resolve_template
        )

    def test_saved_preview_honors_cursor_and_can_be_read_without_writes(self):
        schedule = self.save()
        initial = self.database.read_bytes()
        # Simulate the machine's clock moving to before the original schedule start.
        preview = self.app.schedules.preview(schedule["id"], self.due - 86460, 2)
        self.assertEqual(preview["state"], "enabled")
        self.assertEqual(preview["occurrences"], [iso(self.due), iso(self.due + 86400)])
        self.assertEqual(
            self.app.schedules.journal(schedule["id"], 20), {"entries": []}
        )
        self.assertEqual(self.database.read_bytes(), initial)
        paused = self.save({"version": schedule["version"]}, schedule["id"], "pause")
        self.assertEqual(
            self.app.schedules.preview(paused["id"], self.due - 60, 1)["state"],
            "paused",
        )

    def test_only_observed_skips_are_recorded_and_reasons_not_inferred(self):
        schedule = self.save()
        startup = self.due + 4 * 86400 + 4
        self.app.tick_schedules(startup, startup, check_all=True)
        journal = self.app.schedules.journal(schedule["id"], 20)["entries"]
        self.assertEqual(
            journal,
            [
                {
                    "scheduled_for": iso(self.due),
                    "recorded_at": iso(startup),
                    "decision": "before_scheduler_start",
                    "job_id": None,
                    "receipt": {"job_status": None, "snapshot_revision": None},
                }
            ],
        )
        self.assertEqual(self.app.schedules.list()[0]["last_status"], "missed")
        next_due = self.due + 5 * 86400
        self.app.tick_schedules(next_due + 35, startup)
        with self.app.store.connect() as db:
            db.execute(
                "INSERT INTO jobs (id,status,created_at) VALUES ('occupied','running',?)",
                (iso(next_due),),
            )
        busy = self.due + 6 * 86400
        self.app.tick_schedules(busy + 2, startup)
        journal = self.app.schedules.journal(schedule["id"], 20)["entries"]
        self.assertEqual(
            [entry["decision"] for entry in journal],
            [
                "worker_busy",
                "past_dispatch_window",
                "before_scheduler_start",
            ],
        )
        self.assertEqual(
            [entry["scheduled_for"] for entry in journal],
            [
                iso(busy),
                iso(next_due),
                iso(self.due),
            ],
        )
        self.assertTrue(all(entry["job_id"] is None for entry in journal))

    def test_enqueue_evidence_is_immutable_across_worker_restart_and_schedule_remove(
        self,
    ):
        schedule = self.save()
        with patch.object(self.app, "_start_job") as dispatch:
            self.app.tick_schedules(self.due + 1, self.due - 60)
            self.app.tick_schedules(self.due + 2, self.due - 60)
        dispatch.assert_called_once()
        journal = self.app.schedules.journal(schedule["id"], 20)["entries"]
        self.assertEqual(len(journal), 1)
        self.assertEqual(journal[0]["decision"], "enqueued")
        job_id = journal[0]["job_id"]
        self.assertEqual(self.app.job(job_id)["status"], "queued")
        restarted = TargetApp(self.database, self.app.ansible_bin, self.catalog)
        self.addCleanup(restarted.close)
        restarted.tick_schedules(self.due + 5, self.due + 3, check_all=True)
        expected = journal[0] | {
            "receipt": journal[0]["receipt"] | {"job_status": "failed"}
        }
        self.assertEqual(
            restarted.schedules.journal(schedule["id"], 20)["entries"], [expected]
        )
        self.assertEqual(restarted.job(job_id)["events"][-1]["event"], "interrupted")
        self.save({"version": schedule["version"]}, schedule["id"], "remove")
        with self.assertRaises(KeyError):
            restarted.schedules.journal(schedule["id"], 20)
        with restarted.store.connect() as db:
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM schedule_journal").fetchone()[0], 0
            )
        self.assertIsNotNone(restarted.job(job_id))

    def test_journal_insert_failure_rolls_back_both_cursor_and_queued_job(self):
        schedule = self.save()
        with self.app.store.connect() as db:
            db.execute(
                """CREATE TRIGGER reject_schedule_journal BEFORE INSERT ON schedule_journal
                   BEGIN SELECT RAISE(FAIL, 'test rollback'); END"""
            )
        with patch.object(self.app, "_start_job") as dispatch:
            with self.assertRaises(sqlite3.IntegrityError):
                self.app.tick_schedules(self.due, self.due - 60)
        dispatch.assert_not_called()
        self.assertEqual(self.app.schedules.list()[0]["next_run_at"], iso(self.due))
        self.assertIsNone(self.app.schedules.list()[0]["last_status"])
        self.assertEqual(self.app.schedules.journal(schedule["id"], 20)["entries"], [])
        self.assertEqual(self.app.jobs(), [])

    def test_journal_does_not_invent_entries_for_legacy_state_or_template_review(self):
        custom = {
            "name": "Local ping",
            "description": "",
            "group": "Operations",
            "playbook_id": "connectivity",
            "inventory_id": "local",
            "target_group": "development",
        }
        template = self.app.templates.save(custom, "create")
        schedule = self.save(template=template["id"])
        with self.app.store.connect() as db:
            db.execute(
                "UPDATE schedules SET last_status='missed',last_occurrence=?",
                (self.due - 86400,),
            )
        self.assertEqual(self.app.schedules.journal(schedule["id"], 20)["entries"], [])
        self.app.templates.save({"version": 1}, "archive", template["id"])
        self.app.tick_schedules(self.due - 30, self.due - 40, check_all=True)
        self.assertEqual(
            self.app.schedules.preview(schedule["id"], self.due - 30, 2)["state"],
            "review_required",
        )
        self.assertEqual(self.app.schedules.journal(schedule["id"], 20)["entries"], [])

    def test_retention_and_read_limit_are_bounded(self):
        schedule = self.save()
        for i in range(JOURNAL_RETENTION + 3):
            self.app.tick_schedules(self.due + i * 86400 + 31, self.due - 60)
        with self.app.store.connect() as db:
            count, oldest = db.execute(
                "SELECT COUNT(*), MIN(scheduled_for) FROM schedule_journal"
            ).fetchone()
        self.assertEqual(count, JOURNAL_RETENTION)
        self.assertEqual(oldest, self.due + 3 * 86400)
        self.assertEqual(
            len(self.app.schedules.journal(schedule["id"], 50)["entries"]), 50
        )
        with self.assertRaises(ValueError):
            self.app.schedules.journal(schedule["id"], 51)

    def test_routes_apply_signed_in_read_and_admin_csrf_boundaries(self):
        record = self.save()
        auth = AuthManager(self.app.store)
        sessions = {
            role: auth.create_session(
                {"name": role, "sub": role, "issuer": ISSUER, "roles": [role]},
                time.time() + 60,
            )
            for role in ("viewer", "operator", "admin")
        }
        server = ThreadingHTTPServer(
            ("127.0.0.1", 0), make_handler(self.app, auth, "a" * 64, "b" * 64)
        )
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def request(method, path, role=None, csrf=True, origin=None):
            headers = {
                "Content-Type": "application/json",
                "Authorization": "Bearer " + "b" * 64,
            }
            if method == "POST":
                headers["Origin"] = origin or f"http://127.0.0.1:{server.server_port}"
            if role:
                session, token = sessions[role]
                headers["Cookie"] = f"{SESSION_COOKIE}={session}"
                headers["X-CSRF-Token"] = token if csrf else "wrong"
            with closing(
                HTTPConnection("127.0.0.1", server.server_port, timeout=5)
            ) as client:
                body = (
                    json.dumps({"rule": RULE, "count": 2}) if method == "POST" else None
                )
                client.request(method, path, body=body, headers=headers)
                response = client.getresponse()
                return response.status, json.loads(response.read())

        root = f"/api/schedules/{record['id']}"
        self.assertEqual(request("GET", root + "/preview")[0], 401)
        self.assertEqual(request("GET", root + "/journal")[0], 401)
        original = self.database.read_bytes()
        self.assertEqual(
            request("GET", root + "/journal", "viewer"), (200, {"entries": []})
        )
        status, preview = request("GET", root + "/preview?count=1", "viewer")
        self.assertEqual(status, 200)
        self.assertEqual(preview["state"], "enabled")
        self.assertEqual(len(preview["occurrences"]), 1)
        self.assertEqual(request("GET", root + "/preview?count=11", "viewer")[0], 400)
        self.assertEqual(
            request("GET", root + "/preview?count=1&count=2", "viewer")[0], 400
        )
        self.assertEqual(request("GET", root + "/journal?limit=0", "viewer")[0], 400)
        stale = "/api/schedules/schedule-00000000-0000-0000-0000-000000000000"
        self.assertEqual(request("GET", stale + "/preview", "viewer")[0], 404)
        self.assertEqual(request("GET", stale + "/journal", "viewer")[0], 404)
        draft = "/api/schedules/preview"
        self.assertEqual(request("POST", draft, "viewer")[0], 403)
        self.assertEqual(request("POST", draft, "operator")[0], 403)
        self.assertEqual(request("POST", draft, "admin", False)[0], 403)
        self.assertEqual(
            request("POST", draft, "admin", origin="https://invalid.example")[0], 403
        )
        status, preview = request("POST", draft, "admin")
        self.assertEqual(status, 200)
        self.assertEqual(preview["state"], "draft")
        self.assertEqual(len(preview["occurrences"]), 2)
        self.assertEqual(self.database.read_bytes(), original)

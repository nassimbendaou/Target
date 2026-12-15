"""One-off maintenance windows on approved local schedule definitions."""

import json
import shutil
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
from backend.auth import ISSUER, SESSION_COOKIE, AuthManager
from backend.catalog import JobCatalog
from backend.jobs import TargetApp
from backend.schedules import ScheduleConflict, draft_preview, iso, validate_maintenance

RULE = {"frequency": "daily", "time": "09:00", "timezone": "UTC"}
DAY = 86400
DUE = int(datetime.fromisoformat("2026-04-06T09:00:00+00:00").timestamp())
CONFIG = {
    "name": "Local check",
    "template_id": "local-smoke",
    "enabled": True,
    "rule": RULE,
}
WINDOW = {
    "starts_at": "2026-04-06T11:00:00+02:00",
    "ends_at": "2026-04-07T04:00:00-05:00",
}
EXPECTED = {"starts_at": iso(DUE), "ends_at": iso(DUE + DAY)}


class MaintenanceValidationTests(unittest.TestCase):
    def test_validate_normalizes_offsets_and_accepts_javascript_iso(self):
        self.assertEqual(validate_maintenance(WINDOW), EXPECTED)
        self.assertEqual(
            validate_maintenance(WINDOW | {"ends_at": "2026-04-07T09:00:00.000Z"})[
                "ends_at"
            ],
            "2026-04-07T09:00:00+00:00",
        )

    def test_invalid_or_ambiguous_window_rejected(self):
        for start in (
            "2026-04-06T08:00:00",
            "2026-04-06T08:00",
            "2026-04-06T08:00:00-00:00",
            "2026-04-06T08:00:00.001Z",
            "2026-04-31T08:00:00Z",
            "2026-04-06T08:00:00+00:60",
            "2026-04-06T08:00:00+24:00",
            "0001-01-01T00:00:00+23:59",
            True,
            None,
        ):
            with self.subTest(start=start), self.assertRaises(ValueError):
                validate_maintenance(WINDOW | {"starts_at": start})
        for window in (
            {},
            [],
            {"starts_at": WINDOW["starts_at"]},
            WINDOW | {"end_inclusive": True},
            WINDOW | {"starts_at": EXPECTED["ends_at"]},
            WINDOW | {"starts_at": "2026-04-08T09:00:00+01:00"},
        ):
            with self.subTest(window=window), self.assertRaises(ValueError):
                validate_maintenance(window)

    def test_preview_keeps_all_dates_and_marks_half_open_subset(self):
        result = draft_preview(
            {"rule": RULE, "count": 3, "maintenance": WINDOW}, DUE - 1
        )
        self.assertEqual(result["maintenance"], EXPECTED)
        self.assertEqual(
            result["occurrences"], [iso(DUE), iso(DUE + DAY), iso(DUE + 2 * DAY)]
        )
        self.assertEqual(result["maintenance_occurrences"], [iso(DUE)])
        # During fall-back the recurrence uses the first 02:30, not the
        # alternate UTC instant represented by a different offset.
        fall = draft_preview(
            {
                "rule": RULE | {"timezone": "Europe/Paris", "time": "02:30"},
                "count": 2,
                "maintenance": {
                    "starts_at": "2026-10-25T02:25:00+01:00",
                    "ends_at": "2026-10-25T02:35:00+01:00",
                },
            },
            datetime.fromisoformat("2026-10-24T22:00:00+00:00").timestamp(),
        )
        self.assertEqual(fall["occurrences"][0], "2026-10-25T00:30:00+00:00")
        self.assertEqual(fall["maintenance_occurrences"], [])


class MaintenanceRuntimeTests(unittest.TestCase):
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

    def save(self, data, schedule_id=None, operation="create", instant=DUE - 60):
        return self.app.schedules.save(
            data, schedule_id, operation, instant, self.app._resolve_template
        )

    def entries(self, schedule):
        return self.app.schedules.journal(schedule["id"], 20)["entries"]

    def test_legacy_migration_and_omitted_update_preserve_scope(self):
        legacy = self.save(CONFIG)
        self.app.close()
        with self.app.store.connect() as db:
            db.execute("ALTER TABLE schedules DROP COLUMN maintenance")
        self.app = TargetApp(self.database, self.app.ansible_bin, self.catalog)
        self.addCleanup(self.app.close)
        self.assertEqual(self.app.schedules.list(), [legacy])
        ident = legacy["id"]
        with_window = self.save(
            CONFIG | {"version": legacy["version"], "maintenance": WINDOW},
            ident,
            "update",
        )
        self.assertEqual(with_window["maintenance"], EXPECTED)
        self.assertEqual(with_window["next_run_at"], iso(DUE))
        with self.assertRaises(ScheduleConflict):
            self.save(
                CONFIG | {"version": legacy["version"], "maintenance": None},
                ident,
                "update",
            )
        old_client = self.save(
            CONFIG | {"version": with_window["version"], "name": "Renamed"},
            ident,
            "update",
        )
        self.assertEqual(old_client["maintenance"], EXPECTED)
        paused = self.save({"version": old_client["version"]}, ident, "pause")
        resumed = self.save({"version": paused["version"]}, ident, "resume")
        self.assertEqual(resumed["maintenance"], EXPECTED)
        cleared = self.save(
            CONFIG | {"version": resumed["version"], "maintenance": None},
            ident,
            "update",
        )
        self.assertIsNone(cleared["maintenance"])

    def test_maintenance_skips_due_not_poll_time_and_restart_never_replays(self):
        schedule = self.save(
            CONFIG | {"maintenance": {"starts_at": iso(DUE), "ends_at": iso(DUE + 1)}}
        )
        with patch.object(self.app, "_start_job") as dispatch:
            self.app.tick_schedules(DUE + 2, DUE - 60)
            self.app.tick_schedules(DUE + 3, DUE - 60)
        dispatch.assert_not_called()
        self.assertEqual(
            self.entries(schedule),
            [
                {
                    "scheduled_for": iso(DUE),
                    "recorded_at": iso(DUE + 2),
                    "decision": "maintenance_window",
                    "job_id": None,
                    "receipt": {"job_status": None, "snapshot_revision": None},
                }
            ],
        )
        self.assertEqual(self.app.schedules.list()[0]["last_status"], "maintenance")
        self.assertEqual(self.app.jobs(), [])
        self.app.close()
        self.app = TargetApp(self.database, self.app.ansible_bin, self.catalog)
        self.addCleanup(self.app.close)
        self.app.tick_schedules(DUE + 10, DUE + 8, check_all=True)
        self.assertEqual(len(self.entries(schedule)), 1)
        self.assertEqual(self.app.schedules.list()[0]["next_run_at"], iso(DUE + DAY))
        with patch.object(self.app, "_start_job") as dispatch:
            self.app.tick_schedules(DUE + DAY, DUE + 8)
        dispatch.assert_called_once()
        self.assertEqual(self.entries(schedule)[0]["decision"], "enqueued")

    def test_end_boundary_other_schedule_and_manual_running_are_unaffected(self):
        blocked = self.save(CONFIG | {"maintenance": WINDOW})
        boundary = self.save(
            CONFIG
            | {
                "name": "At exclusive end",
                "maintenance": {"starts_at": iso(DUE - 90), "ends_at": iso(DUE)},
            }
        )
        with patch.object(self.app, "_start_job") as dispatch:
            self.app.tick_schedules(DUE, DUE - 10)
            dispatch.assert_called_once()
        self.assertEqual(self.entries(boundary)[0]["decision"], "enqueued")
        self.assertEqual(self.entries(blocked)[0]["decision"], "maintenance_window")
        with self.app.store.connect() as db:
            db.execute("UPDATE jobs SET status = 'succeeded'")
        # A manual launch of the exact same template remains authorized while
        # its schedule is in maintenance; a due check does not touch the job.
        manual_scope = self.save(CONFIG | {"maintenance": WINDOW})
        with patch.object(self.app, "_start_job") as dispatch:
            manual = self.app.launch("local-smoke")
            with self.app.store.connect() as db:
                db.execute(
                    "UPDATE jobs SET status = 'running' WHERE id = ?", (manual["id"],)
                )
            self.app.tick_schedules(DUE, DUE - 10)
            dispatch.assert_called_once()
        self.assertEqual(self.app.job(manual["id"])["status"], "running")
        self.assertEqual(
            self.entries(manual_scope)[0]["decision"], "maintenance_window"
        )

    def test_late_and_startup_skip_preserve_actual_reason_not_maintenance(self):
        startup = self.save(CONFIG | {"maintenance": WINDOW})
        late = self.save(CONFIG | {"maintenance": WINDOW})
        self.app.tick_schedules(DUE + 1, DUE + 1, check_all=True)
        self.assertEqual(self.entries(startup)[0]["decision"], "before_scheduler_start")
        # A normally eligible future window does not mark past occurrences
        # retrospectively; only the persisted due cursor is observed.
        self.save(
            CONFIG
            | {
                "version": late["version"],
                "maintenance": {
                    "starts_at": iso(DUE + DAY),
                    "ends_at": iso(DUE + 2 * DAY),
                },
            },
            late["id"],
            "update",
        )
        self.app.tick_schedules(DUE + DAY + 31, DUE + 1)
        self.assertEqual(self.entries(late)[0]["decision"], "past_dispatch_window")
        self.assertEqual(self.app.jobs(), [])

    def test_clear_after_skip_leaves_journal_unchanged(self):
        schedule = self.save(CONFIG | {"maintenance": WINDOW})
        self.app.tick_schedules(DUE, DUE - 60)
        original = self.entries(schedule)
        cleared = self.save(
            CONFIG | {"version": schedule["version"], "maintenance": None},
            schedule["id"],
            "update",
            instant=DUE + 2,
        )
        self.assertIsNone(cleared["maintenance"])
        self.assertEqual(self.entries(schedule), original)

    def test_http_crud_auth_and_non_mutating_previews(self):
        auth = AuthManager(self.app.store)
        sessions = {
            role: auth.create_session(
                {"name": role, "sub": role, "issuer": ISSUER, "roles": [role]},
                time.time() + 60,
            )
            for role in ("viewer", "operator", "admin")
        }
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.app, auth))
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def request(method, path, role, payload=None, csrf=True):
            session, token = sessions[role]
            headers = {
                "Content-Type": "application/json",
                "Origin": f"http://127.0.0.1:{server.server_port}",
                "Cookie": f"{SESSION_COOKIE}={session}",
                "X-CSRF-Token": token if csrf else "wrong",
            }
            with closing(
                HTTPConnection("127.0.0.1", server.server_port, timeout=5)
            ) as client:
                body = json.dumps(payload) if payload is not None else None
                client.request(method, path, body=body, headers=headers)
                response = client.getresponse()
                return response.status, json.loads(response.read())

        root = "/api/schedules"
        config = CONFIG | {"maintenance": WINDOW}
        self.assertEqual(request("POST", root, "operator", config)[0], 403)
        self.assertEqual(request("POST", root, "admin", config, csrf=False)[0], 403)
        self.assertEqual(
            request("POST", root, "admin", CONFIG | {"maintenance": {}})[0], 400
        )
        code, record = request("POST", root, "admin", config)
        self.assertEqual(code, 201)
        self.assertEqual(record["maintenance"], EXPECTED)
        path = f"{root}/{record['id']}"
        code, preview = request("GET", path + "/preview", "viewer")
        self.assertEqual(code, 200)
        self.assertEqual(preview["maintenance"], EXPECTED)
        original = self.database.read_bytes()
        code, draft = request(
            "POST", root + "/preview", "admin", {"rule": RULE, "maintenance": WINDOW}
        )
        self.assertEqual(code, 200)
        self.assertEqual(draft["maintenance"], EXPECTED)
        self.assertEqual(self.database.read_bytes(), original)
        clear = CONFIG | {"version": record["version"], "maintenance": None}
        self.assertEqual(request("PUT", path, "viewer", clear)[0], 403)
        self.assertEqual(request("PUT", path, "admin", clear, csrf=False)[0], 403)
        code, cleared = request("PUT", path, "admin", clear)
        self.assertEqual(code, 200)
        self.assertIsNone(cleared["maintenance"])

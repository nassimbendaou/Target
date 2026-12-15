"""Opt-in aggregate health at the HTTP boundary and inside the scheduler loop."""

import http.client
import json
import shutil
import sqlite3
import tempfile
import threading
import time
import unittest
from contextlib import closing
from datetime import datetime
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from backend.api import make_handler
from backend.auth import ISSUER, SESSION_COOKIE, AuthManager
from backend.catalog import JobCatalog
from backend.jobs import TargetApp
from backend.monitoring import HEALTH_PATH, METRICS_PATH, STATUS_PATH

MONITOR_TOKEN = "a" * 64
DIAGNOSTICS_TOKEN = "b" * 64
WALL_NOW = datetime.fromisoformat("2026-04-06T09:00:00+00:00").timestamp()
IDLE = {"has_waiting_jobs": False, "oldest_wait_seconds": None}


class MonitoringHealthTests(unittest.TestCase):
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

    def start_api(self, token=MONITOR_TOKEN):
        auth = AuthManager(self.app.store)
        session, _ = auth.create_session(
            {"name": "admin", "sub": "admin", "issuer": ISSUER, "roles": ["admin"]},
            time.time() + 60,
        )
        self.cookie = f"{SESSION_COOKIE}={session}"
        server = ThreadingHTTPServer(
            ("127.0.0.1", 0), make_handler(self.app, auth, token, DIAGNOSTICS_TOKEN)
        )
        thread = threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.01}
        )
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server.server_port

    def request(
        self, port, path=HEALTH_PATH, token=MONITOR_TOKEN, method="GET", **headers
    ):
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        with closing(
            http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        ) as client:
            client.request(method, path, headers=headers)
            with client.getresponse() as response:
                return response.status, response.read()

    def insert(self, rows):
        with self.app.store.connect() as db:
            db.executemany(
                "INSERT INTO jobs(id, status, created_at, output) VALUES (?, ?, ?, 'private-output')",
                rows,
            )

    def assert_health(self, port, queue=IDLE, scheduler=None):
        code, result = self.request(port)
        self.assertEqual(code, 200)
        self.assertEqual(
            json.loads(result),
            {
                "queue": queue,
                "scheduler": {"last_success_age_seconds": scheduler},
            },
        )

    def metrics(self, port):
        code, raw = self.request(port, METRICS_PATH)
        self.assertEqual(code, 200)
        self.assertNotIn(b"private-", raw)
        return {
            line.split(" ", 1)[0]: int(line.split(" ", 1)[1])
            for line in raw.decode("ascii").splitlines()
            if not line.startswith("#")
        }

    def test_idle_healthy_and_startup_unknown_are_distinct(self):
        port = self.start_api()
        self.assert_health(port)
        expected = {
            "target_queue_has_waiting_jobs": 0,
            "target_queue_oldest_wait_known": 0,
            "target_queue_oldest_wait_seconds": 0,
            "target_scheduler_last_success_known": 0,
            "target_scheduler_last_success_age_seconds": 0,
        }
        original = self.database.read_bytes()
        gauges = self.metrics(port)
        self.assertEqual(len(gauges), 13)
        self.assertEqual({name: gauges[name] for name in expected}, expected)
        self.app.start_scheduler()
        deadline = time.monotonic() + 2
        while (
            self.app.scheduler_last_success_age() is None
            and time.monotonic() < deadline
        ):
            time.sleep(0.01)
        code, raw = self.request(port)
        self.assertEqual(code, 200)
        result = json.loads(raw)
        self.assertEqual(result["queue"], IDLE)
        self.assertGreaterEqual(result["scheduler"]["last_success_age_seconds"], 0)
        self.assertEqual(self.metrics(port)["target_scheduler_last_success_known"], 1)
        self.assertEqual(self.database.read_bytes(), original)

    def test_oldest_queue_age_uses_instants_and_excludes_running_and_terminal(self):
        self.insert(
            [
                ("private-newer", "queued", "2026-04-06T08:57:30+00:00"),
                ("private-oldest", "queued", "2026-04-06T10:55:30+02:00"),
                ("private-running", "running", "2026-04-06T07:00:00+00:00"),
                ("private-cancelling", "cancelling", "2026-04-06T07:00:00+00:00"),
                ("private-failed", "failed", "1900-01-01T04:00:00+00:00"),
            ]
        )
        port = self.start_api()
        original = self.database.read_bytes()
        with patch("backend.monitoring.time", SimpleNamespace(time=lambda: WALL_NOW)):
            self.assert_health(
                port, {"has_waiting_jobs": True, "oldest_wait_seconds": 270}
            )
            gauges = self.metrics(port)
        self.assertEqual(gauges['target_jobs{status="queued"}'], 2)
        self.assertEqual(gauges["target_queue_has_waiting_jobs"], 1)
        self.assertEqual(gauges["target_queue_oldest_wait_known"], 1)
        self.assertEqual(gauges["target_queue_oldest_wait_seconds"], 270)
        self.assertEqual(self.database.read_bytes(), original)

    def test_malformed_naive_or_future_waiting_timestamp_is_unknown(self):
        port = self.start_api()
        for value in (
            "private-not-a-date",
            "2026-04-06T08:00:00",
            "2026-04-06T09:00:01Z",
        ):
            with self.subTest(value=value):
                with self.app.store.connect() as db:
                    db.execute("DELETE FROM jobs")
                self.insert(
                    [
                        ("private-invalid", "queued", value),
                        ("private-valid", "queued", "2026-04-06T08:00:00Z"),
                    ]
                )
                with patch(
                    "backend.monitoring.time", SimpleNamespace(time=lambda: WALL_NOW)
                ):
                    self.assert_health(
                        port, {"has_waiting_jobs": True, "oldest_wait_seconds": None}
                    )
                    gauges = self.metrics(port)
                self.assertEqual(gauges["target_queue_has_waiting_jobs"], 1)
                self.assertEqual(gauges["target_queue_oldest_wait_known"], 0)
                self.assertEqual(gauges["target_queue_oldest_wait_seconds"], 0)

    def test_failed_checks_do_not_forge_success_and_monotonic_age_survives_wall_rollback(
        self,
    ):
        port = self.start_api()
        mono = [100.0]
        wall = [200.0]
        checks = []

        def observe(_, started_at, check_all):
            checks.append((started_at, check_all))
            if len(checks) != 2:
                raise sqlite3.OperationalError("private scheduler failure")

        def wait(_):
            if len(checks) == 1:
                self.assert_health(port)  # First failure cannot invent a heartbeat.
            mono[0] += 12.0
            wall[0] -= 40.0
            if len(checks) >= 2:
                self.assert_health(port, scheduler=(len(checks) - 1) * 12)
            if len(checks) == 3:
                self.app.scheduler_stop.set()

        fake_time = SimpleNamespace(time=lambda: wall[0], monotonic=lambda: mono[0])
        with (
            patch("backend.jobs.time", fake_time),
            patch.object(self.app, "tick_schedules", side_effect=observe),
            patch.object(self.app.scheduler_stop, "wait", side_effect=wait),
            self.assertLogs("backend.jobs", "WARNING") as logs,
        ):
            self.app._schedule_loop(200.0)
            self.assertEqual(
                self.metrics(port)["target_scheduler_last_success_age_seconds"], 24
            )
        self.assertEqual(checks, [(200.0, True), (200.0, True), (200.0, False)])
        self.assertNotIn("private scheduler failure", str(logs.output))

    def test_scope_and_unavailable_are_not_idle(self):
        port = self.start_api()
        self.assertEqual(self.request(self.start_api(None))[0], 404)
        self.assertEqual(self.request(port, token=None, Cookie=self.cookie)[0], 401)
        self.assertEqual(self.request(port, token=DIAGNOSTICS_TOKEN)[0], 401)
        self.assertEqual(self.request(port, Origin="http://localhost:5173")[0], 401)
        self.assertEqual(self.request(port, Host="nonlocal.invalid")[0], 403)
        self.assertEqual(self.request(port, HEALTH_PATH + "?select=ids")[0], 400)
        for method in ("POST", "PUT"):
            self.assertEqual(self.request(port, method=method)[0], 405)
        with patch.object(
            self.app.store,
            "connect",
            side_effect=sqlite3.OperationalError("private path"),
        ):
            for path in (HEALTH_PATH, METRICS_PATH, STATUS_PATH):
                self.assertEqual(
                    self.request(port, path),
                    (503, b'{"error": "Monitoring snapshot unavailable"}'),
                )

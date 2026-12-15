"""Recorded occurrence receipts use only the explicit run link and manifest."""

import json
import shutil
import sqlite3
import tempfile
import threading
import time
import unittest
from contextlib import closing, contextmanager
from datetime import datetime
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from backend.api import make_handler
from backend.auth import ISSUER, SESSION_COOKIE, AuthManager
from backend.catalog import LEGACY_TEMPLATE, JobCatalog
from backend.jobs import TargetApp
from backend.schedules import iso

DUE = int(datetime.fromisoformat("2026-04-06T09:00:00+00:00").timestamp())
CONFIG = {
    "name": "Local check",
    "template_id": "local-connectivity",
    "enabled": True,
    "rule": {"frequency": "daily", "time": "09:00", "timezone": "UTC"},
}
NO_RECEIPT = {"job_status": None, "snapshot_revision": None}


class ScheduleReceiptTests(unittest.TestCase):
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

    def save(
        self, payload=CONFIG, schedule_id=None, operation="create", instant=DUE - 5
    ):
        return self.app.schedules.save(
            payload, schedule_id, operation, instant, self.app._resolve_template
        )

    def entry(self, schedule_id):
        return self.app.schedules.journal(schedule_id, 1)["entries"][0]

    def test_real_scheduled_success_and_busy_occurrence_with_immutable_revision(self):
        schedules = [self.save(), self.save(CONFIG | {"name": "Second check"})]
        self.app.tick_schedules(DUE, DUE - 10)
        pair = [(row, self.entry(row["id"])) for row in schedules]
        created, initial = next(
            item for item in pair if item[1]["decision"] == "enqueued"
        )
        busy = next(item[1] for item in pair if item[1]["decision"] == "worker_busy")
        self.assertEqual(busy["receipt"], NO_RECEIPT)
        self.assertIsNone(busy["job_id"])
        job_id = initial["job_id"]
        deadline = time.monotonic() + 15
        while (
            self.app.job(job_id)["status"] in {"queued", "running"}
            and time.monotonic() < deadline
        ):
            time.sleep(0.03)
        self.assertEqual(self.app.job(job_id)["status"], "succeeded")
        original = self.entry(created["id"])
        self.assertEqual(
            original,
            {
                "scheduled_for": iso(DUE),
                "recorded_at": iso(DUE),
                "decision": "enqueued",
                "job_id": job_id,
                "receipt": {
                    "job_status": "succeeded",
                    "snapshot_revision": self.app.approved["local-connectivity"][0][
                        "revision"
                    ],
                },
            },
        )
        updated = CONFIG | {
            "version": created["version"],
            "name": "Renamed",
            "template_id": "local-smoke",
            "rule": CONFIG["rule"] | {"timezone": "Europe/Paris"},
            "maintenance": {"starts_at": iso(DUE + 10), "ends_at": iso(DUE + 60)},
        }
        self.save(updated, created["id"], "update", instant=DUE + 5)
        self.assertEqual(self.entry(created["id"]), original)

    def test_unavailable_or_unrecognized_evidence_is_never_guessed(self):
        schedule = self.save()
        good_manifest = self.app.approved["local-connectivity"][0]
        id_missing, id_legacy, id_bad, id_unknown, id_unstored, id_corrupt = (
            str(uuid4()) for _ in range(6)
        )
        invalid_link = "private-external-reference"
        with self.app.store.connect() as db:
            db.executemany(
                "INSERT INTO jobs(id,status,created_at,template,output) VALUES (?, ?, ?, ?, 'private-log')",
                [
                    (id_legacy, "failed", iso(DUE), json.dumps(LEGACY_TEMPLATE)),
                    (
                        id_bad,
                        "running",
                        iso(DUE),
                        json.dumps(good_manifest | {"name": "tampered"}),
                    ),
                    (id_unknown, "private-status", iso(DUE), json.dumps(good_manifest)),
                    (id_unstored, "cancelled", iso(DUE), json.dumps(good_manifest)),
                    (id_corrupt, "timed_out", iso(DUE), "{not json"),
                    (invalid_link, "succeeded", iso(DUE), json.dumps(good_manifest)),
                ],
            )
            db.executemany(
                "INSERT INTO job_inputs(job_id,files) VALUES (?, 'private-input')",
                [
                    (value,)
                    for value in (
                        id_legacy,
                        id_bad,
                        id_unknown,
                        id_corrupt,
                        invalid_link,
                    )
                ],
            )
            db.executemany(
                """INSERT INTO schedule_journal(schedule_id, scheduled_for, recorded_at, decision, job_id)
                   VALUES (?, ?, ?, ?, ?)""",
                [
                    (schedule["id"], DUE + n, DUE + n + 1, decision, linked)
                    for n, (decision, linked) in enumerate(
                        (
                            ("enqueued", id_missing),
                            ("enqueued", id_legacy),
                            ("enqueued", id_bad),
                            ("enqueued", id_unknown),
                            ("enqueued", id_unstored),
                            ("enqueued", id_corrupt),
                            ("enqueued", invalid_link),
                            ("maintenance_window", id_unknown),
                            ("private-decision", id_unknown),
                        )
                    )
                ],
            )
        rows = list(reversed(self.app.schedules.journal(schedule["id"], 20)["entries"]))
        self.assertEqual(rows[0]["job_id"], id_missing)
        self.assertEqual(rows[0]["receipt"], NO_RECEIPT)
        self.assertEqual(
            [x["receipt"] for x in rows[1:6]],
            [
                {"job_status": "failed", "snapshot_revision": None},
                {"job_status": "running", "snapshot_revision": None},
                {"job_status": None, "snapshot_revision": good_manifest["revision"]},
                {"job_status": "cancelled", "snapshot_revision": None},
                {"job_status": "timed_out", "snapshot_revision": None},
            ],
        )
        self.assertEqual([x["job_id"] for x in rows[6:]], [None, None, None])
        self.assertEqual([x["receipt"] for x in rows[6:]], [NO_RECEIPT] * 3)
        self.assertEqual(rows[-1]["decision"], "unknown")
        self.assertNotIn("private-", json.dumps(rows))

    def test_actual_http_requires_app_session_and_receipt_read_never_fetches_raw_fields(
        self,
    ):
        schedule = self.save()
        with patch.object(self.app, "_start_job"):
            self.app.tick_schedules(DUE, DUE - 10)
        auth = AuthManager(self.app.store)
        session, _ = auth.create_session(
            {"name": "viewer", "sub": "viewer", "issuer": ISSUER, "roles": ["viewer"]},
            time.time() + 60,
        )
        server = ThreadingHTTPServer(
            ("127.0.0.1", 0), make_handler(self.app, auth, "a" * 64, "b" * 64)
        )
        thread = threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.01}
        )
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        path = f"/api/schedules/{schedule['id']}/journal?limit=1"
        connect = self.app.store.connect
        forbidden = {
            ("jobs", "output"),
            ("job_inputs", "files"),
            ("job_events", "actor"),
        }

        def private_fields(opcode, table, column, *_):
            if opcode == sqlite3.SQLITE_READ and (table, column) in forbidden:
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        @contextmanager
        def monitored_connection():
            with connect() as db:
                db.set_authorizer(private_fields)
                yield db

        def request(headers):
            with closing(
                HTTPConnection("127.0.0.1", server.server_port, timeout=5)
            ) as client:
                client.request("GET", path, headers=headers)
                with client.getresponse() as response:
                    return response.status, json.loads(response.read())

        before = self.database.read_bytes()
        with patch.object(self.app.store, "connect", monitored_connection):
            for token in ("a" * 64, "b" * 64):
                self.assertEqual(request({"Authorization": f"Bearer {token}"})[0], 401)
            code, result = request({"Cookie": f"{SESSION_COOKIE}={session}"})
        self.assertEqual(code, 200)
        self.assertEqual(
            result["entries"][0]["receipt"],
            {
                "job_status": "queued",
                "snapshot_revision": self.app.approved["local-connectivity"][0][
                    "revision"
                ],
            },
        )
        self.assertEqual(self.database.read_bytes(), before)

"""Receipt-scoped passage search: real HTTP, real local worker and safe fallback."""

import json
import shutil
import sqlite3
import tempfile
import threading
import time
import unittest
from contextlib import closing, contextmanager, redirect_stderr
from datetime import datetime
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from io import StringIO
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

from backend.api import make_handler
from backend.auth import ISSUER, SESSION_COOKIE, AuthManager
from backend.catalog import JobCatalog
from backend.jobs import TargetApp
from backend.passages import MAX_EVENTS, search
from backend.passages_ranker import PassageReranker, configured_reranker
from backend.schedules import iso
from backend.storage import record_event

DUE = int(datetime.fromisoformat("2026-04-06T09:00:00+00:00").timestamp())
CONFIG = {
    "name": "Local check",
    "template_id": "local-connectivity",
    "enabled": True,
    "rule": {"frequency": "daily", "time": "09:00", "timezone": "UTC"},
}


class PassageTests(unittest.TestCase):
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

    def save(self, payload=CONFIG):
        return self.app.schedules.save(
            payload, None, "create", DUE - 5, self.app._resolve_template
        )

    def start_api(self, ranker=None):
        auth = AuthManager(self.app.store)
        sessions = {}
        for role in ("viewer", "operator", "admin"):
            sessions[role] = auth.create_session(
                {"name": role, "sub": role, "issuer": ISSUER, "roles": [role]},
                time.time() + 60,
            )
        server = ThreadingHTTPServer(
            ("127.0.0.1", 0), make_handler(self.app, auth, "a" * 64, "b" * 64, ranker)
        )
        thread = threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.01}
        )
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def ask(
            schedule,
            payload,
            role="viewer",
            path_suffix="",
            method="POST",
            csrf=True,
            origin=None,
        ):
            port = server.server_port
            headers = {
                "Content-Type": "application/json",
                "Origin": origin or f"http://127.0.0.1:{port}",
            }
            if role in sessions:
                session, token = sessions[role]
                headers["Cookie"] = f"{SESSION_COOKIE}={session}"
                if csrf:
                    headers["X-CSRF-Token"] = token
            elif role:
                headers["Authorization"] = f"Bearer {role}"
            path = f"/api/schedules/{schedule['id']}/passages" + path_suffix
            with closing(HTTPConnection("127.0.0.1", port, timeout=5)) as client:
                client.request(method, path, body=json.dumps(payload), headers=headers)
                with client.getresponse() as response:
                    return response.status, json.loads(response.read())

        return ask

    def test_real_producer_projects_exact_timeline_link_and_no_other_run(self):
        first = self.save()
        second = self.save(CONFIG | {"name": "Other scheduled check"})
        self.app.tick_schedules(DUE, DUE - 10)
        pair = [
            (row, self.app.schedules.journal(row["id"], 1)["entries"][0])
            for row in (first, second)
        ]
        schedule, entry = next(
            item for item in pair if item[1]["decision"] == "enqueued"
        )
        busy, _ = next(item for item in pair if item[1]["decision"] == "worker_busy")
        job_id = entry["job_id"]
        deadline = time.monotonic() + 15
        while (
            self.app.job(job_id)["status"] in {"queued", "running"}
            and time.monotonic() < deadline
        ):
            time.sleep(0.03)
        self.assertEqual(self.app.job(job_id)["status"], "succeeded")
        exact = next(
            event["id"]
            for event in self.app.job(job_id)["events"]
            if event["event"] == "succeeded"
        )
        with self.app.store.connect() as db:
            fake = str(uuid4())
            db.execute(
                "INSERT INTO jobs(id,status,created_at,output) VALUES (?, 'failed', ?, 'secret logger')",
                (fake, iso(DUE)),
            )
            record_event(db, fake, "failed", {"name": "private canary"})
            record_event(db, job_id, "private-event-type", {"name": "private canary"})

        ask = self.start_api()
        before = self.database.read_bytes()
        code, result = ask(schedule, {"scheduled_for": iso(DUE), "query": "réussi"})
        self.assertEqual(code, 200)
        self.assertEqual(
            result,
            {
                "mode": "lexical",
                "passages": [
                    {
                        "kind": "run_event",
                        "title": "Run succeeded",
                        "text": "The worker recorded a successful finish.",
                        "job_id": job_id,
                        "event_id": exact,
                    }
                ],
            },
        )
        self.assertEqual(
            ask(schedule, {"scheduled_for": iso(DUE), "query": "échec"})[1]["passages"],
            [],
        )
        self.assertEqual(
            ask(schedule, {"scheduled_for": iso(DUE), "query": "private canary"})[1][
                "passages"
            ],
            [],
        )
        skipped = ask(busy, {"scheduled_for": iso(DUE), "query": "occupé"})[1][
            "passages"
        ]
        self.assertEqual(
            [(part["kind"], part["job_id"], part["event_id"]) for part in skipped],
            [("decision", None, None)],
        )
        self.assertEqual(self.database.read_bytes(), before)

    def test_http_scope_auth_no_query_logging_and_forbidden_sql_fields(self):
        schedule = self.save()
        with patch.object(self.app, "_start_job"):
            self.app.tick_schedules(DUE, DUE - 10)
        ask = self.start_api()
        payload = {"scheduled_for": iso(DUE), "query": "queued"}
        self.assertEqual(ask(schedule, payload, role=None)[0], 401)
        self.assertEqual(ask(schedule, payload, role="a" * 64)[0], 401)
        self.assertEqual(ask(schedule, payload, role="b" * 64)[0], 401)
        self.assertEqual(ask(schedule, payload, csrf=False)[0], 403)
        self.assertEqual(
            ask(schedule, payload, origin="https://invalid.example")[0], 403
        )
        self.assertEqual(ask(schedule, payload, method="PUT")[0], 405)
        self.assertEqual(ask(schedule, payload, method="GET")[0], 404)
        self.assertEqual(ask(schedule, payload | {"job_id": str(uuid4())})[0], 400)
        self.assertEqual(ask(schedule, payload | {"query": "a" * 161})[0], 400)
        self.assertEqual(
            ask(schedule, payload | {"scheduled_for": iso(DUE + 1)})[0], 404
        )
        self.assertEqual(ask({"id": "schedule-" + str(uuid4())}, payload)[0], 404)
        for role in ("viewer", "operator", "admin"):
            self.assertEqual(ask(schedule, payload, role=role)[0], 200)

        connect = self.app.store.connect

        def authorizer(opcode, table, column, *_):
            if opcode == sqlite3.SQLITE_READ and (
                table in {"job_inputs"}
                or (table, column)
                in {
                    ("job_events", "actor"),
                    ("job_events", "occurred_at"),
                    ("jobs", "output"),
                    ("jobs", "template"),
                    ("schedules", "spec"),
                }
            ):
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        @contextmanager
        def monitored_connection():
            with connect() as db:
                db.set_authorizer(authorizer)
                yield db

        logs = StringIO()
        with (
            patch.object(self.app.store, "connect", monitored_connection),
            redirect_stderr(logs),
        ):
            self.assertEqual(ask(schedule, payload)[0], 200)
            result = ask(schedule, payload | {"query": "PRIVATE-BODY-CANARY"})
            self.assertEqual(result, (200, {"mode": "lexical", "passages": []}))
            self.assertEqual(
                ask(schedule, payload, path_suffix="?q=PRIVATE-URL-CANARY")[0], 400
            )
        self.assertNotIn("PRIVATE-", logs.getvalue())

    def test_cap_same_candidates_and_lexical_fallback(self):
        schedule = self.save()
        with patch.object(self.app, "_start_job"):
            self.app.tick_schedules(DUE, DUE - 10)
        job_id = self.app.schedules.journal(schedule["id"], 1)["entries"][0]["job_id"]
        with self.app.store.connect() as db:
            for index in range(MAX_EVENTS + 2):
                record_event(db, job_id, "failed" if index == 0 else "succeeded")
        payload = {"scheduled_for": iso(DUE), "query": "execution"}
        baseline = search(self.app.store, schedule["id"], payload)
        self.assertEqual(len(baseline["passages"]), 3)
        score = Mock(return_value=[1, 2, 3, 4, 5])
        with_ranker = search(self.app.store, schedule["id"], payload, Mock(score=score))
        self.assertEqual(with_ranker["mode"], "reranked")
        self.assertEqual(len(score.call_args.args[1]), 5)
        self.assertEqual(len(with_ranker["passages"]), 3)
        self.assertNotEqual(baseline["passages"], with_ranker["passages"])
        score.reset_mock()
        ask = self.start_api(Mock(score=score))
        keyword = payload | {"keyword_only": True}
        before = self.database.read_bytes()
        self.assertEqual(ask(schedule, keyword), (200, baseline))
        self.assertEqual(ask(schedule, keyword, role=None)[0], 401)
        self.assertEqual(ask(schedule, keyword, csrf=False)[0], 403)
        self.assertEqual(
            ask(schedule, keyword | {"scheduled_for": iso(DUE + 1)})[0], 404
        )
        self.assertEqual(ask(schedule, keyword | {"job_id": job_id})[0], 400)
        for invalid in (False, None, 1, 0, "true", [], {}):
            with self.subTest(keyword_only=invalid):
                self.assertEqual(
                    ask(schedule, payload | {"keyword_only": invalid})[0], 400
                )
        score.assert_not_called()
        self.assertEqual(ask(schedule, payload), (200, with_ranker))
        score.assert_called_once()
        self.assertEqual(self.database.read_bytes(), before)
        self.assertEqual(
            search(self.app.store, schedule["id"], payload | {"query": "échec"})[
                "passages"
            ],
            [],
        )
        unavailable = Mock(score=Mock(return_value=None))
        self.assertEqual(
            search(self.app.store, schedule["id"], payload, unavailable),
            baseline | {"mode": "lexical_fallback"},
        )
        unavailable.score.reset_mock()
        search(
            self.app.store,
            schedule["id"],
            payload | {"query": "ZZZ-not-present"},
            unavailable,
        )
        unavailable.score.assert_not_called()

    def test_local_model_is_disabled_by_default_and_busy_or_invalid_falls_back(self):
        with patch.dict("os.environ", {}, clear=True):
            self.assertIsNone(configured_reranker())
        scorer = PassageReranker(self.database.parent / "missing-model")
        with self.assertLogs("backend.passages_ranker", "WARNING") as logs:
            self.assertIsNone(scorer.score("private query", ["one", "two"]))
        self.assertNotIn("private", str(logs.output))
        with patch("backend.passages_ranker.LocalReranker") as load:
            self.assertIsNone(scorer.score("again", ["one", "two"]))
            load.assert_not_called()
        healthy = PassageReranker(self.database.parent)
        with healthy._slot:
            self.assertIsNone(healthy.score("during contention", ["one", "two"]))
        with patch(
            "backend.passages_ranker.LocalReranker",
            return_value=lambda *_: [float("nan"), 1],
        ):
            with self.assertLogs("backend.passages_ranker", "WARNING"):
                self.assertIsNone(healthy.score("invalid scores", ["one", "two"]))

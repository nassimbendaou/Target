"""Contract checks for the bounded, separately authenticated machine projection."""

import http.client
import json
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing, contextmanager
from http.server import ThreadingHTTPServer
from io import BytesIO, StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlencode

from backend import diagnostics, monitoring, server
from backend.api import make_handler
from backend.monitoring_mcp import serve
from backend.storage import JobStore

TOKEN = "b" * 64
AGGREGATE = "a" * 64
AUTH = {"Authorization": f"Bearer {TOKEN}"}
MONITOR = {"Authorization": f"Bearer {AGGREGATE}"}
ID = "62af4ab9-260a-479d-8a7a-5309f628f316"


def mcp_exchange(messages, writer, token=AGGREGATE, diagnostics_token=TOKEN):
    source = BytesIO(
        "".join(
            json.dumps({"jsonrpc": "2.0", **msg}) + "\n" for msg in messages
        ).encode()
    )
    serve(source, writer, token, diagnostics_token)
    return {
        response["id"]: response
        for response in map(json.loads, writer.getvalue().splitlines())
    }


class DiagnosticsTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = JobStore(Path(directory.name) / "target.sqlite3")

    def insert(self, key, status, code=None, started=None, events=()):
        with self.store.connect() as db:
            db.execute(
                """INSERT INTO jobs (id,status,created_at,started_at,return_code,template,output)
                   VALUES (?,?,'SENSITIVE_DATE_CANARY',?,?,?,'LOG_CANARY')""",
                (key, status, started, code, json.dumps({"name": "TEMPLATE_CANARY"})),
            )
            for event in events:
                db.execute(
                    "INSERT INTO job_events (job_id,event,occurred_at,actor) VALUES (?,?,?,?)",
                    (key, event, "EVENT_DATE_CANARY", '{"name":"ACTOR_CANARY"}'),
                )
            db.execute(
                "INSERT INTO job_inputs (job_id,files) VALUES (?,?)",
                (key, '{"playbook":"INPUT_CANARY"}'),
            )

    def start_api(self, token=TOKEN, aggregate=AGGREGATE, store=None):
        instance = ThreadingHTTPServer(
            ("127.0.0.1", 0),
            make_handler(
                SimpleNamespace(store=store or self.store),
                SimpleNamespace(session=lambda _: None),
                aggregate,
                token,
            ),
        )
        thread = threading.Thread(
            target=instance.serve_forever, kwargs={"poll_interval": 0.01}
        )
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(instance.server_close)
        self.addCleanup(instance.shutdown)
        return instance.server_port

    def request(self, port, path=diagnostics.PATH, headers=None, method="GET"):
        with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=3)) as conn:
            conn.request(method, path, headers=headers if headers is not None else AUTH)
            with conn.getresponse() as response:
                return response.status, json.loads(response.read())

    def page(self, port, **kwargs):
        path = diagnostics.PATH + ("?" + urlencode(kwargs) if kwargs else "")
        code, result = self.request(port, path)
        self.assertEqual(code, 200, result)
        return result

    def test_scopes_are_opt_in_isolated_and_not_authorized_by_browser_cookies(self):
        disabled = self.start_api(token=None)
        self.assertEqual(self.request(disabled)[0], 404)
        self.assertEqual(self.request(disabled, method="POST")[0], 404)
        enabled = self.start_api()
        for bad in (
            {},
            MONITOR,
            {**AUTH, "Origin": "http://127.0.0.1:5173"},
            {**AUTH, "Cookie": "target_session=fake"},
        ):
            self.assertEqual(self.request(enabled, headers=bad)[0], 401)
        self.assertEqual(
            self.request(enabled, headers={**AUTH, "Host": "invalid"})[0], 403
        )
        self.assertEqual(self.request(enabled, monitoring.STATUS_PATH)[0], 401)
        self.assertEqual(self.request(enabled, "/api/jobs")[0], 401)
        self.assertEqual(self.request(enabled, "/api/schedules")[0], 401)
        self.assertEqual(self.request(enabled, method="PUT")[0], 405)
        self.assertEqual(self.request(enabled, method="POST")[0], 405)
        self.assertEqual(
            self.request(
                enabled,
                "/api/jobs",
                method="POST",
                headers={**AUTH, "Origin": "http://127.0.0.1:5173"},
            )[0],
            401,
        )
        self.assertEqual(self.request(enabled, monitoring.STATUS_PATH, MONITOR)[0], 200)

    def test_duplicated_authorization_is_not_accepted(self):
        port = self.start_api()
        with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=3)) as conn:
            conn.putrequest("GET", diagnostics.PATH)
            conn.putheader("Authorization", AUTH["Authorization"])
            conn.putheader("Authorization", AUTH["Authorization"])
            conn.endheaders()
            with conn.getresponse() as response:
                self.assertEqual(response.status, 401)

    def test_projection_is_read_only_and_reads_no_payload_columns(self):
        self.insert(ID, "failed", code=91, started="STARTED_CANARY")
        self.insert("LEGACY_ID_CANARY", "UNEXPECTED_STATUS_CANARY")
        self.insert("TIMEOUT_ID_CANARY", "timed_out")
        self.insert("PRESTART_ID_CANARY", "failed")
        self.insert("INTERRUPTED_ID_CANARY", "failed", code=2, events=("interrupted",))
        self.insert("EVENT_START_ID_CANARY", "failed", code=-313, events=("started",))
        self.insert("UNKNOWN_ID_CANARY", "failed", started="STARTED_CANARY")
        original = self.store.database.read_bytes()
        store = self.store

        @contextmanager
        def scoped_connection():
            with store.connect() as db:
                db.execute("PRAGMA query_only = ON")
                allowed = {
                    "jobs": {"ROWID", "id", "status", "started_at", "return_code"},
                    "job_events": {"job_id", "event"},
                }

                def authorize(action, table, column, _db, _source):
                    return (
                        sqlite3.SQLITE_DENY
                        if action == sqlite3.SQLITE_READ
                        and column not in allowed.get(table, ())
                        else sqlite3.SQLITE_OK
                    )

                db.set_authorizer(authorize)
                yield db

        port = self.start_api(store=SimpleNamespace(connect=scoped_connection))
        response = self.page(port)
        self.assertEqual(set(response), {"schema_version", "runs", "next_cursor"})
        self.assertEqual(response["schema_version"], 1)
        self.assertIsNone(response["next_cursor"])
        self.assertEqual(
            response["runs"],
            [
                {"run_id": None, "status": "failed", "reason": "unclassified_failure"},
                {"run_id": None, "status": "failed", "reason": "nonzero_exit"},
                {"run_id": None, "status": "failed", "reason": "interrupted"},
                {"run_id": None, "status": "failed", "reason": "no_start_recorded"},
                {"run_id": None, "status": "timed_out", "reason": "deadline"},
                {"run_id": None, "status": "other", "reason": "none"},
                {"run_id": ID, "status": "failed", "reason": "nonzero_exit"},
            ],
        )
        self.assertNotIn("CANARY", json.dumps(response))
        self.assertEqual(self.store.database.read_bytes(), original)

    def test_pagination_is_bounded_and_stable_across_new_insertions(self):
        ids = [f"00000000-0000-4000-8000-{i:012x}" for i in range(1, 24)]
        for id in ids:
            self.insert(id, "succeeded")
        port = self.start_api()
        default = self.page(port)
        self.assertEqual(len(default["runs"]), 20)
        more = self.page(port, limit=3)
        self.assertEqual([run["run_id"] for run in more["runs"]], ids[-3:][::-1])
        new = "76cf4ab9-260a-479d-8a7a-5309f628f316"
        self.insert(new, "succeeded")
        cursor = more["next_cursor"]
        self.assertIsInstance(cursor, str)
        tail = self.page(port, limit=50, cursor=cursor)
        self.assertEqual([run["run_id"] for run in tail["runs"]], ids[:-3][::-1])
        self.assertIsNone(tail["next_cursor"])
        self.assertEqual(self.page(port, limit=1)["runs"][0]["run_id"], new)
        tampered = ("A" if cursor[0] != "A" else "B") + cursor[1:]
        self.assertEqual(
            self.request(port, f"{diagnostics.PATH}?cursor={tampered}")[0], 400
        )
        rotated = self.start_api(token="c" * 64)
        self.assertEqual(
            self.request(
                rotated,
                f"{diagnostics.PATH}?cursor={cursor}",
                {"Authorization": f"Bearer {'c' * 64}"},
            )[0],
            400,
        )

    def test_invalid_queries_are_rejected_after_auth_without_echo(self):
        port = self.start_api()
        for query in (
            "limit=0",
            "limit=51",
            "limit=+1",
            "limit=01",
            "limit=1&limit=2",
            "cursor=",
            "cursor=bad",
            "echo=CANARY",
            "limit=1&cursor=x&other=y",
        ):
            with self.subTest(query=query):
                status, result = self.request(port, f"{diagnostics.PATH}?{query}")
                self.assertEqual(status, 400)
                self.assertNotIn("CANARY", json.dumps(result))
        self.assertEqual(
            self.request(port, f"{diagnostics.PATH}?echo=CANARY", {})[0], 401
        )

    def test_same_token_refused_by_server_and_mcp(self):
        with self.assertRaises(ValueError):
            make_handler(None, None, TOKEN, TOKEN)
        with self.assertRaises(ValueError):
            serve(BytesIO(), StringIO(), TOKEN, TOKEN)
        with (
            patch("backend.server.shutil.which", return_value="/usr/bin/true"),
            patch("backend.server.load_token", return_value=TOKEN),
            patch("backend.server.diagnostics.load_token", return_value=TOKEN),
            patch("backend.server.ThreadingHTTPServer") as listener,
            self.assertRaisesRegex(SystemExit, "different token values"),
        ):
            server.main()
        listener.assert_not_called()

    def test_mcp_scope_advertisement_and_rest_parity(self):
        self.insert(ID, "timed_out")
        self.insert("old", "failed")
        port = self.start_api()
        first = self.page(port, limit=1)
        cursor = first["next_cursor"]
        tail = self.page(port, limit=1, cursor=cursor)
        messages = [
            {"id": 1, "method": "initialize"},
            {"method": "notifications/initialized"},
            {"id": 2, "method": "tools/list"},
            {
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "target_run_diagnostics",
                    "arguments": {"limit": 1},
                },
            },
            {
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "target_run_diagnostics",
                    "arguments": {"limit": 1, "cursor": cursor},
                },
            },
            {
                "id": 5,
                "method": "tools/call",
                "params": {
                    "name": "target_run_diagnostics",
                    "arguments": {"limit": 1, "url": "unapproved"},
                },
            },
            {"id": 6, "method": "tools/call", "params": {"name": "target_job_status"}},
        ]
        connection = http.client.HTTPConnection
        with patch(
            "backend.monitoring_mcp.http.client.HTTPConnection",
            side_effect=lambda host, _, timeout: connection(
                host, port, timeout=timeout
            ),
        ):
            result = mcp_exchange(messages, StringIO(), token=None)
        tools = result[2]["result"]["tools"]
        self.assertEqual([tool["name"] for tool in tools], ["target_run_diagnostics"])
        self.assertTrue(tools[0]["annotations"]["readOnlyHint"])
        self.assertEqual(json.loads(result[3]["result"]["content"][0]["text"]), first)
        self.assertEqual(json.loads(result[4]["result"]["content"][0]["text"]), tail)
        self.assertEqual(result[5]["error"]["code"], -32602)
        self.assertEqual(result[6]["error"]["code"], -32602)

    def test_mcp_stale_cursor_recovers_by_calling_without_cursor(self):
        self.insert(ID, "timed_out")
        self.insert("old", "failed")
        cursor = self.page(self.start_api(), limit=1)["next_cursor"]
        rotated_token = "c" * 64
        port = self.start_api(token=rotated_token)
        auth = {"Authorization": f"Bearer {rotated_token}"}
        first_path = f"{diagnostics.PATH}?limit=1"
        self.assertEqual(
            self.request(port, f"{first_path}&cursor={cursor}", auth)[0], 400
        )
        expected = self.request(port, first_path, auth)
        self.assertEqual(expected[0], 200)

        messages = [
            {"id": 1, "method": "initialize"},
            {"method": "notifications/initialized"},
            {
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "target_run_diagnostics",
                    "arguments": {"limit": 1, "cursor": cursor},
                },
            },
            {
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "target_run_diagnostics",
                    "arguments": {"limit": 1},
                },
            },
        ]
        connection = http.client.HTTPConnection
        with patch(
            "backend.monitoring_mcp.http.client.HTTPConnection",
            side_effect=lambda host, _, timeout: connection(
                host, port, timeout=timeout
            ),
        ) as requests:
            result = mcp_exchange(messages, StringIO(), diagnostics_token=rotated_token)
        self.assertEqual(requests.call_count, 2)
        self.assertEqual(
            result[2]["result"],
            {
                "isError": True,
                "content": [
                    {
                        "type": "text",
                        "text": "Target rejected diagnostics pagination. For a fresh walk, call without a cursor.",
                    }
                ],
            },
        )
        self.assertEqual(
            json.loads(result[3]["result"]["content"][0]["text"]), expected[1]
        )

    def test_mcp_keeps_generic_errors_outside_diagnostics_cursor_400(self):
        for status, name, arguments in (
            (400, "target_run_diagnostics", {}),
            (401, "target_run_diagnostics", {"cursor": "a" * 32}),
            (503, "target_run_diagnostics", {"cursor": "a" * 32}),
            (400, "target_job_status", {}),
        ):
            with self.subTest(status=status, name=name):
                messages = [
                    {"id": 1, "method": "initialize"},
                    {"method": "notifications/initialized"},
                    {
                        "id": 2,
                        "method": "tools/call",
                        "params": {"name": name, "arguments": arguments},
                    },
                ]
                with patch("backend.monitoring_mcp.http.client.HTTPConnection") as ctor:
                    conn = ctor.return_value
                    response = conn.getresponse.return_value.__enter__.return_value
                    response.status = status
                    result = mcp_exchange(messages, StringIO())[2]["result"]
                conn.request.assert_called_once()
                response.read.assert_not_called()
                conn.close.assert_called_once()
                self.assertEqual(
                    result,
                    {
                        "isError": True,
                        "content": [
                            {
                                "type": "text",
                                "text": "Target integration unavailable. Check the local API and the corresponding token file.",
                            }
                        ],
                    },
                )

    def test_mcp_rejects_an_unrecognized_or_expanded_response(self):
        for run in (
            {"run_id": "unvalidated", "status": "failed", "reason": "none"},
            {"run_id": ID, "status": "failed", "reason": "CANARY"},
            {"run_id": ID, "status": "failed", "reason": "none", "log": "CANARY"},
        ):
            with self.assertRaises(ValueError):
                diagnostics.validate_response(
                    {"schema_version": 1, "runs": [run], "next_cursor": None}, 1, TOKEN
                )

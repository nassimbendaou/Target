import http.client
import json
import tempfile
import threading
import unittest
from contextlib import closing
from http.server import ThreadingHTTPServer
from io import BytesIO, StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from backend.api import make_handler
from backend.monitoring import METRICS_PATH, STATUS_PATH, load_token
from backend.monitoring_mcp import serve
from backend.storage import JobStore

TOKEN = "a" * 64
AUTH = {"Authorization": f"Bearer {TOKEN}"}


class MonitoringTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = JobStore(Path(directory.name) / "db")
        with self.store.connect() as db:
            db.executemany(
                "INSERT INTO jobs (id,status,created_at,output) VALUES (?, ?, 'now', 'secret')",
                [(f"private-{i}", "failed") for i in range(101)]
                + [
                    ("private-timeout", "timed_out"),
                    ("private-success", "succeeded"),
                    ("private-unknown", "bad-label"),
                ],
            )

    def start_api(self, token):
        server = ThreadingHTTPServer(
            ("127.0.0.1", 0),
            make_handler(
                SimpleNamespace(
                    store=self.store, scheduler_last_success_age=lambda: None
                ),
                SimpleNamespace(session=lambda _: None),
                token,
            ),
        )
        thread = threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.01}
        )
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server.server_port

    def request(self, port, path, headers=None, method="GET"):
        with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=3)) as conn:
            conn.request(method, path, headers=headers or {})
            with conn.getresponse() as response:
                return (
                    response.status,
                    response.getheader("Content-Type"),
                    response.read(),
                )

    def test_token_file_is_strict_and_bounded(self):
        token_path = self.store.database.parent / "token"
        with patch.dict(
            "os.environ", {"TARGET_MONITORING_TOKEN_FILE": str(token_path)}
        ):
            token_path.write_bytes(TOKEN.encode() + b"\n")
            self.assertEqual(load_token(), TOKEN)
            for suffix in (b" " * 128 + b"secret", b"\n\n", b"a"):
                with self.subTest(suffix=suffix), self.assertRaises(ValueError):
                    token_path.write_bytes(TOKEN.encode() + suffix)
                    load_token()

    def test_auth_disabled_by_default_and_no_write_or_other_access(self):
        self.assertEqual(self.request(self.start_api(None), STATUS_PATH, AUTH)[0], 404)
        port = self.start_api(TOKEN)
        self.assertEqual(self.request(port, STATUS_PATH)[0], 401)
        self.assertEqual(
            self.request(port, METRICS_PATH, {"Authorization": "Bearer wrong"})[0], 401
        )
        self.assertEqual(
            self.request(
                port, METRICS_PATH, {**AUTH, "Origin": "http://localhost:5173"}
            )[0],
            401,
        )
        self.assertEqual(
            self.request(port, METRICS_PATH, {**AUTH, "Host": "invalid"})[0], 403
        )
        self.assertEqual(self.request(port, STATUS_PATH, AUTH, "POST")[0], 405)
        self.assertEqual(self.request(port, "/api/jobs", AUTH)[0], 401)

    def test_rest_and_prometheus_expose_only_fixed_aggregate(self):
        port = self.start_api(TOKEN)
        code, content_type, body = self.request(port, STATUS_PATH, AUTH)
        self.assertEqual(code, 200)
        self.assertIn("application/json", content_type)
        statuses = json.loads(body)["jobs_by_status"]
        self.assertEqual(statuses["failed"], 101)
        self.assertEqual(statuses["timed_out"], 1)
        self.assertEqual(statuses["succeeded"], 1)
        self.assertEqual(statuses["other"], 1)
        self.assertNotIn(b"secret", body)
        code, content_type, body = self.request(port, METRICS_PATH, AUTH)
        self.assertEqual(code, 200)
        self.assertIn("version=0.0.4", content_type)
        self.assertIn(b'target_jobs{status="failed"} 101\n', body)
        self.assertIn(b'target_jobs{status="running"} 0\n', body)
        self.assertNotIn(b"bad-label", body)
        self.assertNotIn(b"private-", body)

    def test_mcp_lists_and_calls_exactly_one_read_only_tool(self):
        port = self.start_api(TOKEN)
        messages = [
            ("tools/list", 1, {}),
            ("initialize", 2, {"protocolVersion": "2025-11-25"}),
            ("notifications/initialized", None, {}),
            ("tools/list", 3, {}),
            ("tools/call", 4, {"name": "target_job_status", "arguments": {}}),
            (
                "tools/call",
                5,
                {"name": "target_job_status", "arguments": {"url": "not-allowed"}},
            ),
        ]
        reader = BytesIO(
            "".join(
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "method": method,
                        "params": params,
                        **({"id": id_} if id_ is not None else {}),
                    }
                )
                + "\n"
                for method, id_, params in messages
            ).encode()
        )
        writer = StringIO()
        connection = http.client.HTTPConnection
        with patch(
            "backend.monitoring_mcp.http.client.HTTPConnection",
            side_effect=lambda host, _, timeout: connection(
                host, port, timeout=timeout
            ),
        ):
            serve(reader, writer, TOKEN)
        events = {
            event["id"]: event
            for event in map(json.loads, writer.getvalue().splitlines())
        }
        self.assertEqual(events[1]["error"]["code"], -32002)
        self.assertEqual(events[2]["result"]["protocolVersion"], "2025-11-25")
        tools = events[3]["result"]["tools"]
        self.assertEqual([tool["name"] for tool in tools], ["target_job_status"])
        self.assertTrue(tools[0]["annotations"]["readOnlyHint"])
        payload = json.loads(events[4]["result"]["content"][0]["text"])
        self.assertEqual(payload["jobs_by_status"]["failed"], 101)
        self.assertEqual(events[5]["error"]["code"], -32602)

    def test_mcp_does_not_relay_transport_errors(self):
        messages = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize"},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "target_job_status"},
            },
        ]
        reader = BytesIO("".join(json.dumps(msg) + "\n" for msg in messages).encode())
        writer = StringIO()
        with patch(
            "backend.monitoring_mcp.read_status", side_effect=ValueError("private data")
        ):
            serve(reader, writer, TOKEN)
        self.assertTrue(
            json.loads(writer.getvalue().splitlines()[-1])["result"]["isError"]
        )
        self.assertNotIn("private data", writer.getvalue())

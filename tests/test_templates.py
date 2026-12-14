"""Role boundaries, persistence, approval, and execution of custom templates."""

import http.client
import json
import shutil
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from backend.api import make_handler
from backend.auth import AuthManager, ISSUER, SESSION_COOKIE
from backend.catalog import JobCatalog
from backend.jobs import TargetApp

DEFINITION = {
    "name": "Morning smoke",
    "description": "Check the local development machine.",
    "group": "Operations",
    "playbook_id": "smoke",
    "inventory_id": "local",
    "target_group": "control",
}


class CustomTemplatesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = JobCatalog(shutil.which("ansible-inventory"))

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / "target.sqlite3"
        self.app = TargetApp(self.database, shutil.which("true"), self.catalog)
        self.addCleanup(self.app.close)
        auth = AuthManager(self.app.store)
        self.sessions = {
            role: auth.create_session(
                {"name": role, "issuer": ISSUER, "sub": role, "roles": [role]},
                time.time() + 120,
            )
            for role in ("viewer", "operator", "admin")
        }
        self.server = ThreadingHTTPServer(
            ("127.0.0.1", 0), make_handler(self.app, auth)
        )
        self.addCleanup(self.server.server_close)
        self.thread = threading.Thread(target=self.server.serve_forever)
        self.thread.start()
        self.addCleanup(self.shutdown)

    def shutdown(self):
        self.server.shutdown()
        self.thread.join(timeout=3)

    def request(self, method, path, value=None, role="admin", headers=None):
        port = self.server.server_port
        request_headers = {"Origin": f"http://127.0.0.1:{port}"}
        if role:
            identifier, csrf = self.sessions[role]
            request_headers["Cookie"] = f"{SESSION_COOKIE}={identifier}"
            request_headers["X-CSRF-Token"] = csrf
        if value is not None:
            request_headers["Content-Type"] = "application/json"
        request_headers.update(headers or {})
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            connection.request(
                method,
                path,
                body=json.dumps(value) if value is not None else None,
                headers=request_headers,
            )
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def create(self, **overrides):
        status, result = self.request("POST", "/api/templates", DEFINITION | overrides)
        self.assertEqual(status, 201, result)
        return result

    def listed(self, template_id, role="viewer"):
        status, catalog = self.request("GET", "/api/catalog", role=role)
        self.assertEqual(status, 200)
        return next(
            (row for row in catalog["templates"] if row["id"] == template_id), None
        )

    def wait(self, job_id):
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            job = self.app.job(job_id)
            if job["finished_at"]:
                return job
            time.sleep(0.025)
        self.fail(f"Run {job_id} did not finish")

    def test_only_admin_mutates_with_same_origin_csrf_and_no_client_role_overrides(
        self,
    ):
        saved = self.create()
        item = f"/api/templates/{saved['id']}"
        for role in ("viewer", "operator"):
            for method, path, data in [
                ("POST", "/api/templates", DEFINITION),
                ("PUT", item, DEFINITION | {"version": 1}),
                ("POST", f"{item}/archive", {"version": 1}),
            ]:
                status, _ = self.request(method, path, data, role, {"X-Role": "admin"})
                self.assertEqual(status, 403)
        self.assertEqual(
            self.request("POST", "/api/templates", DEFINITION, None)[0], 401
        )
        self.assertEqual(
            self.request(
                "POST",
                "/api/templates",
                DEFINITION,
                headers={"X-CSRF-Token": "invalid"},
            )[0],
            403,
        )
        self.assertEqual(
            self.request(
                "PUT", item, DEFINITION, headers={"Origin": "https://example.invalid"}
            )[0],
            403,
        )
        self.assertEqual(
            self.request("PUT", "/api/templates/local-smoke", DEFINITION)[0], 404
        )
        for role in ("viewer", "operator", "admin"):
            self.assertEqual(
                self.request("GET", "/api/auth/session", role=role)[1][
                    "can_manage_templates"
                ],
                role == "admin",
            )

    def test_only_references_and_bounded_plain_text_are_accepted(self):
        for change in (
            {"playbook": "playbooks/other.yml"},
            {"command": "custom"},
            {"extra_vars": {}},
            {"actor": "another admin"},
            {"playbook_id": "../playbook.yml"},
            {"playbook_id": "https://example.invalid/playbook.yml"},
            {"inventory_id": "external"},
            {"target_group": "all"},
            {"target_group": "control:development"},
            {"target_group": "--limit"},
            {"group": "  "},
            {"name": "bad\x00name"},
            {"description": "X" * 301},
        ):
            with self.subTest(change=change):
                status, _ = self.request("POST", "/api/templates", DEFINITION | change)
                self.assertEqual(status, 400)
        saved = self.create(
            group="all",
            name="   Vérification locale  ",
            description="Line one\nLine two",
        )
        self.assertEqual(
            saved["group"], "all"
        )  # Display grouping is not a host pattern.
        self.assertEqual(saved["name"], "Vérification locale")

    def test_optimistic_version_prevents_stale_edit_and_archive(self):
        saved = self.create()
        root = f"/api/templates/{saved['id']}"
        edit = DEFINITION | {"version": 1, "name": "New version"}
        status, updated = self.request("PUT", root, edit)
        self.assertEqual(status, 200)
        self.assertEqual(updated["version"], 2)
        self.assertEqual(self.request("PUT", root, edit)[0], 409)
        self.assertEqual(
            self.request("POST", root + "/archive", {"version": 1})[0], 409
        )
        self.assertEqual(self.listed(saved["id"])["name"], "New version")
        self.assertEqual(
            self.request("POST", root + "/archive", {"version": 2})[0], 200
        )

    def test_custom_run_survives_edit_restart_and_archive_with_distinct_snapshots(self):
        self.app.ansible_bin = shutil.which("ansible-playbook")
        saved = self.create()
        template_id = saved["id"]
        root = f"/api/templates/{template_id}"
        status, first = self.request(
            "POST", "/api/jobs", {"template_id": template_id}, "operator"
        )
        self.assertEqual(status, 201)
        first = self.wait(first["id"])
        self.assertEqual(first["status"], "succeeded", first["output"])
        self.assertIn("Report the host", first["output"])
        self.assertEqual(first["template"]["target_group"], "control")
        self.assertEqual(first["events"][0]["actor"]["name"], "operator")
        status, _ = self.request(
            "PUT",
            root,
            DEFINITION
            | {
                "version": 1,
                "name": "Morning ping",
                "group": "Quality",
                "playbook_id": "connectivity",
                "target_group": "development",
            },
        )
        self.assertEqual(status, 200)
        self.assertEqual(self.listed(template_id)["name"], "Morning ping")
        status, second = self.request(
            "POST", "/api/jobs", {"template_id": template_id}, "operator"
        )
        self.assertEqual(status, 201)
        second = self.wait(second["id"])
        self.assertEqual(second["status"], "succeeded", second["output"])
        self.assertIn("Verify Python module execution", second["output"])
        self.assertEqual(second["template"]["target_group"], "development")
        self.assertNotEqual(
            first["template"]["revision"], second["template"]["revision"]
        )
        self.assertEqual(first["template"]["id"], second["template"]["id"])
        self.assertEqual(self.app.job(first["id"]), first)
        reopened = TargetApp(self.database, shutil.which("true"), self.catalog)
        self.assertEqual(reopened.templates.current()[0]["version"], 2)
        self.assertEqual(
            self.request("POST", root + "/archive", {"version": 2})[0], 200
        )
        self.assertIsNone(self.listed(template_id))
        self.assertEqual(
            self.request("POST", "/api/jobs", {"template_id": template_id}, "operator")[
                0
            ],
            404,
        )
        self.assertEqual(reopened.templates.current(), [])
        self.assertEqual(reopened.job(first["id"])["template"]["name"], "Morning smoke")
        self.assertEqual(reopened.job(second["id"])["template"]["name"], "Morning ping")

    def test_queued_run_keeps_old_inputs_after_same_template_is_edited_and_archived(
        self,
    ):
        saved = self.create()
        with patch("backend.jobs.threading.Thread"):
            queued = self.app.launch(saved["id"])
        self.app.templates.save(
            DEFINITION
            | {
                "version": 1,
                "playbook_id": "connectivity",
                "target_group": "development",
            },
            "update",
            saved["id"],
        )
        self.app.templates.save({"version": 2}, "archive", saved["id"])
        self.app.run(queued["id"])
        job = self.app.job(queued["id"])
        self.assertEqual(job["status"], "succeeded", job["output"])
        self.assertEqual(job["template"], queued["template"])
        self.assertEqual(job["template"]["playbook"], "playbooks/smoke.yml")

    def test_removed_approval_keeps_template_visible_but_unlaunchable_until_edited(
        self,
    ):
        saved = self.create()
        with self.app.store.connect() as db:
            db.execute(
                "UPDATE custom_templates SET playbook_id = 'removed' WHERE id = ?",
                (saved["id"],),
            )
        item = self.listed(saved["id"])
        self.assertFalse(item["available"])
        self.assertEqual(
            self.request("POST", "/api/jobs", {"template_id": saved["id"]})[0], 409
        )
        self.assertEqual(
            self.request(
                "PUT", f"/api/templates/{saved['id']}", DEFINITION | {"version": 1}
            )[0],
            200,
        )
        self.assertTrue(self.listed(saved["id"])["available"])

"""Read-only, exact-instant collision radar through schedule previews."""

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
from backend.schedules import iso


def utc(value):
    return int(datetime.fromisoformat(value + "+00:00").timestamp())


NOW = utc("2026-04-06T08:00:00")
START = utc("2026-04-06T09:00:00")
RULE = {"frequency": "daily", "time": "09:00", "timezone": "UTC"}
PARIS = RULE | {"time": "11:00", "timezone": "Europe/Paris"}


class ScheduleCollisionTests(unittest.TestCase):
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

    def save(self, name, now=NOW, **fields):
        data = {
            "name": name,
            "template_id": "local-smoke",
            "rule": RULE,
            "enabled": True,
        } | fields
        return self.app.schedules.save(
            data, None, "create", now, self.app._resolve_template
        )

    def test_exact_canonical_instant_not_same_clock_label_and_no_priority(self):
        main = self.save("Main")
        paris = self.save("a Paris run", rule=PARIS)
        chicago = self.save(
            "b Chicago run",
            rule=RULE | {"time": "04:00", "timezone": "America/Chicago"},
        )
        self.save("Same wall clock, other instant", rule=PARIS | {"time": "09:00"})
        self.save("One minute later", rule=RULE | {"time": "09:01"})
        preview = self.app.schedules.preview(main["id"], NOW, 1)
        self.assertEqual(
            preview["collisions"],
            [
                {
                    "scheduled_for": iso(START),
                    "schedules": [
                        {
                            "id": paris["id"],
                            "name": "a Paris run",
                            "timezone": "Europe/Paris",
                        },
                        {
                            "id": chicago["id"],
                            "name": "b Chicago run",
                            "timezone": "America/Chicago",
                        },
                    ],
                }
            ],
        )

    def test_excludes_ineligible_schedules_and_maintained_occurrences(self):
        main = self.save(
            "Main",
            maintenance={
                "starts_at": iso(START),
                "ends_at": iso(START + 1),
            },
        )
        other = self.save(
            "Other",
            maintenance={
                "starts_at": iso(START + 86400),
                "ends_at": iso(START + 86401),
            },
        )
        self.save("Paused", enabled=False)
        stale = self.save("Unapproved")
        review = self.save("Review required")
        self.save("Not on durable cursor yet", now=START + 4 * 86400)
        obsolete_zone = self.save("No longer valid zone")
        with self.app.store.connect() as db:
            db.execute(
                "UPDATE schedules SET spec = ? WHERE id = ?",
                (json.dumps(RULE | {"timezone": "Not/IANA"}), obsolete_zone["id"]),
            )
            db.execute(
                "UPDATE schedules SET approved_revision='stale' WHERE id = ?",
                (stale["id"],),
            )
            db.execute(
                "UPDATE schedules SET pause_reason='review' WHERE id = ?",
                (review["id"],),
            )
        preview = self.app.schedules.preview(main["id"], NOW, 3)
        self.assertEqual(preview["maintenance_occurrences"], [iso(START)])
        self.assertEqual(
            preview["collisions"],
            [
                {
                    "scheduled_for": iso(START + 2 * 86400),
                    "schedules": [
                        {"id": other["id"], "name": "Other", "timezone": "UTC"}
                    ],
                }
            ],
        )
        self.assertEqual(
            self.app.schedules.preview(stale["id"], NOW, 3)["collisions"], []
        )
        self.assertEqual(
            self.app.schedules.preview(review["id"], NOW, 3)["collisions"], []
        )

    def test_fold_occurrence_and_coalesced_monthly_slots(self):
        at = utc("2026-10-24T20:00:00")
        expected = "2026-10-25T00:30:00+00:00"
        slots = {
            "frequency": "monthly_weekday",
            "timezone": "Europe/Paris",
            "slots": [
                {"ordinal": 4, "weekday": 7, "time": "02:30"},
                {"ordinal": -1, "weekday": 7, "time": "02:30"},
            ],
        }
        main = self.save("First fall-back passage", now=at, rule=slots)
        first = self.save("UTC first", now=at, rule=RULE | {"time": "00:30"})
        self.save("UTC alternate", now=at, rule=RULE | {"time": "01:30"})
        preview = self.app.schedules.preview(main["id"], at, 1)
        self.assertEqual(
            preview["collisions"],
            [
                {
                    "scheduled_for": expected,
                    "schedules": [
                        {"id": first["id"], "name": first["name"], "timezone": "UTC"}
                    ],
                }
            ],
        )

    def test_results_are_bounded_by_count_and_thirty_elapsed_utc_days(self):
        main = self.save(
            "Three months", rule=RULE | {"frequency": "monthly_date", "day": 20}
        )
        self.save("Daily")
        preview = self.app.schedules.preview(main["id"], NOW, 3)
        self.assertEqual(len(preview["occurrences"]), 3)
        self.assertEqual(len(preview["collisions"]), 1)
        self.assertEqual(
            preview["collisions"][0]["scheduled_for"], "2026-04-20T09:00:00+00:00"
        )
        daily = self.save("Daily 2")
        self.assertEqual(
            len(self.app.schedules.preview(daily["id"], NOW, 1)["collisions"]), 1
        )
        self.assertEqual(
            len(self.app.schedules.preview(daily["id"], NOW, 10)["collisions"]), 10
        )

    def test_draft_excludes_saved_copy_and_honors_flags_and_approval(self):
        original = self.save("Saved copy")
        self.save("Other")
        draft = {
            "rule": RULE,
            "count": 1,
            "schedule_id": original["id"],
            "template_id": "local-smoke",
        }
        preview = self.app.schedules.preview_draft(draft, NOW)
        self.assertEqual(
            [x["name"] for x in preview["collisions"][0]["schedules"]], ["Other"]
        )
        self.assertEqual(
            self.app.schedules.preview_draft(draft | {"enabled": False}, NOW)[
                "collisions"
            ],
            [],
        )
        self.assertEqual(
            self.app.schedules.preview_draft(
                draft | {"template_id": "unavailable"}, NOW
            )["collisions"],
            [],
        )
        self.assertEqual(
            self.app.schedules.preview_draft(
                draft
                | {"maintenance": {"starts_at": iso(START), "ends_at": iso(START + 1)}},
                NOW,
            )["collisions"],
            [],
        )
        for bad in (
            {"schedule_id": None},
            {"schedule_id": "local-smoke"},
            {"enabled": 1},
            {"template_id": True},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.app.schedules.preview_draft(draft | bad, NOW)

    def test_edit_respects_cursor_after_rollback(self):
        self.save("Older matching schedule")
        editing = self.save("Newer schedule after rollback", now=START + 86400)
        result = self.app.schedules.preview_draft(
            {
                "rule": RULE,
                "count": 1,
                "schedule_id": editing["id"],
                "template_id": "local-smoke",
            },
            NOW,
        )
        self.assertEqual(result["occurrences"], [iso(START + 2 * 86400)])
        self.assertEqual(
            result["collisions"][0]["scheduled_for"], iso(START + 2 * 86400)
        )

    def test_what_if_compares_full_utc_horizon_and_honors_maintenance_end(self):
        main = self.save("Main")
        day = 86400
        start = START + 15 * day
        comparison = self.app.schedules.preview_draft(
            {
                "rule": RULE,
                "count": 1,
                "schedule_id": main["id"],
                "version": main["version"],
                "template_id": "local-smoke",
                "maintenance": {
                    "starts_at": iso(start),
                    "ends_at": iso(start + 3 * day),
                },
            },
            START,
        )["comparison"]
        self.assertEqual(comparison["as_of"], iso(START))
        self.assertEqual(comparison["until"], iso(START + 30 * day))
        self.assertEqual(comparison["added"], [])
        self.assertEqual(
            comparison["removed"],
            [
                {"scheduled_for": iso(start + offset * day), "reason": "maintenance"}
                for offset in range(3)
            ],
        )
        self.assertEqual(comparison["saved"]["longest_gap"]["seconds"], day)
        self.assertEqual(
            comparison["draft"]["longest_gap"],
            {
                "starts_at": iso(start - day),
                "ends_at": iso(start + 3 * day),
                "seconds": 4 * day,
            },
        )

    def test_what_if_uses_real_dst_seconds_and_exact_horizon_bounds(self):
        for as_of, start, end, hours in (
            ("2026-03-26T08:00:00", "2026-03-28T08:00:00", "2026-03-31T07:00:00", 95),
            ("2026-10-22T07:00:00", "2026-10-24T07:00:00", "2026-10-27T08:00:00", 97),
        ):
            with self.subTest(as_of=as_of):
                local_rule = RULE | {"timezone": "Europe/Paris"}
                main = self.save(as_of, now=utc(as_of) - 60, rule=local_rule)
                draft = {
                    "rule": local_rule,
                    "schedule_id": main["id"],
                    "version": main["version"],
                    "template_id": "local-smoke",
                    "maintenance": {
                        "starts_at": iso(utc(start)),
                        "ends_at": iso(utc(end)),
                    },
                }
                result = self.app.schedules.preview_draft(draft, utc(as_of))[
                    "comparison"
                ]
                self.assertEqual(len(result["removed"]), 3)
                self.assertEqual(
                    result["draft"]["longest_gap"]["seconds"], hours * 3600
                )
        main = self.save("Exact bounds")
        draft = {
            "rule": RULE,
            "schedule_id": main["id"],
            "version": main["version"],
            "template_id": "local-smoke",
            "enabled": False,
        }
        result = self.app.schedules.preview_draft(draft, START)["comparison"]
        self.assertIsNone(result["draft"]["longest_gap"])
        removed = result["removed"]
        self.assertEqual(len(removed), 30)
        self.assertEqual(removed[0]["scheduled_for"], iso(START + 86400))
        self.assertEqual(removed[-1]["scheduled_for"], result["until"])
        self.assertTrue(all(slot["reason"] == "schedule_paused" for slot in removed))

    def test_real_http_route_scope_and_database_unchanged(self):
        main = self.save("Main")
        self.save("Other")
        auth = AuthManager(self.app.store)
        sessions = {
            role: auth.create_session(
                {"name": role, "sub": role, "issuer": ISSUER, "roles": [role]},
                time.time() + 60,
            )
            for role in ("viewer", "admin")
        }
        server = ThreadingHTTPServer(
            ("127.0.0.1", 0), make_handler(self.app, auth, "a" * 64, "b" * 64)
        )
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def request(method, path, role=None, csrf=True, payload=None):
            headers = {
                "Origin": f"http://127.0.0.1:{server.server_port}",
                "Authorization": "Bearer " + "b" * 64,
                "Content-Type": "application/json",
            }
            if role:
                session, token = sessions[role]
                headers["Cookie"] = f"{SESSION_COOKIE}={session}"
                headers["X-CSRF-Token"] = token if csrf else "wrong"
            with closing(
                HTTPConnection("127.0.0.1", server.server_port, timeout=5)
            ) as client:
                body = json.dumps(payload) if payload is not None else None
                client.request(method, path, body=body, headers=headers)
                response = client.getresponse()
                return response.status, json.loads(response.read())

        root = "/api/schedules"
        saved = f"{root}/{main['id']}/preview?count=1"
        draft = {
            "rule": RULE,
            "template_id": "local-smoke",
            "schedule_id": main["id"],
            "count": 1,
        }
        # Replace only the API module's clock reference, not the shared time module;
        # auth session expiry continues to use the real wall clock.
        from types import SimpleNamespace

        original = self.database.read_bytes()
        with patch("backend.api.time", SimpleNamespace(time=lambda: NOW)):
            compare = draft | {"version": main["version"]}
            self.assertEqual(
                request("POST", root + "/preview", "viewer", payload=compare)[0], 403
            )
            self.assertEqual(
                request(
                    "POST", root + "/preview", "admin", csrf=False, payload=compare
                )[0],
                403,
            )
            code, result = request("POST", root + "/preview", "admin", payload=compare)
            self.assertEqual(code, 200)
            self.assertEqual(result["comparison"]["added"], [])
            self.assertEqual(result["comparison"]["removed"], [])
            self.assertEqual(
                request(
                    "POST", root + "/preview", "admin", payload=compare | {"version": 2}
                )[0],
                409,
            )
            self.assertEqual(request("GET", saved)[0], 401)
            code, preview = request("GET", saved, "viewer")
            self.assertEqual(code, 200)
            self.assertEqual(preview["collisions"][0]["scheduled_for"], iso(START))
            self.assertEqual(
                request("POST", root + "/preview", "viewer", payload=draft)[0], 403
            )
            self.assertEqual(
                request("POST", root + "/preview", "admin", csrf=False, payload=draft)[
                    0
                ],
                403,
            )
            code, result = request("POST", root + "/preview", "admin", payload=draft)
            self.assertEqual(code, 200)
            self.assertEqual(result["collisions"], preview["collisions"])
        self.assertEqual(self.database.read_bytes(), original)
        self.assertEqual(self.app.jobs(), [])
        self.assertEqual(self.app.schedules.journal(main["id"], 10)["entries"], [])

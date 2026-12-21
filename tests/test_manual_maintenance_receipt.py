"""A manual queue entry cannot become the run for an earlier maintenance skip."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

from backend.jobs import TargetApp
from backend.schedules import iso

DUE = 1774684800
TEMPLATE = {
    "id": "local-smoke",
    "name": "Synthetic smoke",
    "playbook": "fixture",
    "inventory": "fixture",
    "target_group": "fixture",
    "target_hosts": ["localhost"],
    "source_hashes": {},
}


class FixtureCatalog:
    def describe(self):
        return {"templates": [TEMPLATE]}

    def execution_files(self, template_id):
        if template_id != TEMPLATE["id"]:
            raise KeyError(template_id)
        return {}


class ManualMaintenanceReceiptTest(unittest.TestCase):
    def test_same_instant_manual_queue_preserves_earlier_maintenance_skip(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            patch("backend.jobs.subprocess.run") as subprocess_run,
        ):
            app = TargetApp(Path(directory) / "target.sqlite3", None, FixtureCatalog())
            self.addCleanup(app.close)
            schedule = app.schedules.save(
                {
                    "name": "Skipped synthetic schedule",
                    "template_id": TEMPLATE["id"],
                    "enabled": True,
                    "rule": {"frequency": "daily", "time": "08:00", "timezone": "UTC"},
                    "maintenance": {"starts_at": iso(DUE), "ends_at": iso(DUE + 60)},
                },
                None,
                "create",
                DUE - 1,
                app._resolve_template,
            )
            self.assertEqual(schedule["next_run_at"], iso(DUE))
            schedule_id = schedule["id"]
            expected = {
                "entries": [
                    {
                        "scheduled_for": iso(DUE),
                        "recorded_at": iso(DUE),
                        "decision": "maintenance_window",
                        "job_id": None,
                        "receipt": {"job_status": None, "snapshot_revision": None},
                    }
                ]
            }
            with patch.object(app, "_start_job") as dispatch:
                app.tick_schedules(DUE, DUE - 10)
                dispatch.assert_not_called()
                self.assertEqual(app.jobs(), [])
                self.assertEqual(app.schedules.journal(schedule_id, 1), expected)
                cursor = app.schedules.list()[0]

                # Match the browser launch path's actor shape with fixture-only data.
                operator = {
                    "issuer": "fixture:manual",
                    "sub": "synthetic-operator",
                    "name": "Synthetic",
                }
                with (
                    patch("backend.jobs.now", return_value=iso(DUE)),
                    patch("backend.storage.now", return_value=iso(DUE)),
                ):
                    manual = app.launch(TEMPLATE["id"], actor=operator)
                self.assertEqual(UUID(manual["id"]).version, 4)
                self.assertNotEqual(manual["id"], schedule_id)
                self.assertEqual(manual["created_at"], iso(DUE))
                self.assertEqual(manual["status"], "queued")
                self.assertEqual(manual["template"]["id"], TEMPLATE["id"])
                self.assertEqual(
                    [event["event"] for event in manual["events"]], ["queued"]
                )
                queued_actor = manual["events"][0]["actor"]
                self.assertEqual(queued_actor["issuer"], "fixture:manual")
                self.assertNotIn("kind", queued_actor)
                dispatch.assert_called_once_with(manual["id"])

            self.assertEqual([job["id"] for job in app.jobs()], [manual["id"]])
            self.assertEqual(app.schedules.journal(schedule_id, 2), expected)
            self.assertEqual(app.schedules.list()[0], cursor)
            self.assertEqual(
                app.schedules.occurrence_start(schedule_id, iso(DUE)),
                {"scheduled_for": iso(DUE), "started": None},
            )
            self.assertEqual(
                app.schedules.occurrence_origin(schedule_id, iso(DUE)),
                {"scheduled_for": iso(DUE), "enqueue_origin": None},
            )
            # Public projection deliberately masks skipped row links. Also
            # verify storage so a wrong association could not pass unnoticed.
            with app.store.connect() as db:
                row = db.execute(
                    "SELECT job_id FROM schedule_journal WHERE schedule_id=? AND scheduled_for=?",
                    (schedule_id, DUE),
                ).fetchone()
            self.assertIsNone(row["job_id"])
            subprocess_run.assert_not_called()

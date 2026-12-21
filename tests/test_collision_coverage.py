"""Radar coverage is neither all projected dates nor a dispatch guarantee."""

import tempfile
import unittest
from pathlib import Path

from backend.schedules import ScheduleStore, iso
from backend.storage import JobStore

START = 1774684800
DAY = 86400
RULE = {"frequency": "daily", "time": "08:00", "timezone": "UTC"}
TEMPLATE = {
    "name": "Synthetic",
    "playbook": "fixture",
    "inventory": "fixture",
    "target_group": "fixture",
    "target_hosts": ["localhost"],
    "source_hashes": {},
}


class CollisionCoverageTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.database = Path(folder.name) / "target.sqlite3"
        self.store = JobStore(self.database)
        self.schedules = ScheduleStore(self.store, self.resolve)

    @staticmethod
    def resolve(_db, template_id):
        if template_id != "fixture":
            raise KeyError(template_id)
        return TEMPLATE, {}

    def add_schedule(self, name, *, start=START + 28 * DAY, **config):
        return self.schedules.save(
            {"name": name, "template_id": "fixture", "rule": RULE, "enabled": True}
            | config,
            None,
            "create",
            start,
            self.resolve,
        )

    def assert_coverage(self, preview, status, days=()):
        self.assertEqual(
            preview["collision_coverage"],
            {
                "status": status,
                "horizon_end": iso(START + 30 * DAY) if status == "available" else None,
                "checked_occurrences": [iso(START + day * DAY) for day in days],
            },
        )

    def test_exact_inclusive_boundary_and_projection_limit(self):
        schedule = self.add_schedule("Selected")
        peer = self.add_schedule("Peer")
        before = self.database.read_bytes()
        preview = self.schedules.preview(schedule["id"], START, 3)
        self.assertEqual(
            preview["occurrences"], [iso(START + day * DAY) for day in (29, 30, 31)]
        )
        self.assert_coverage(preview, "available", (29, 30))
        self.assertEqual(
            preview["collisions"],
            [
                {
                    "scheduled_for": iso(START + day * DAY),
                    "schedules": [
                        {"id": peer["id"], "name": "Peer", "timezone": "UTC"}
                    ],
                }
                for day in (29, 30)
            ],
        )
        self.assert_coverage(
            self.schedules.preview(schedule["id"], START, 1), "available", (29,)
        )
        draft = self.schedules.preview_draft(
            {
                "schedule_id": schedule["id"],
                "version": schedule["version"],
                "rule": RULE,
                "template_id": "fixture",
                "count": 3,
            },
            START,
        )
        self.assertEqual(draft["occurrences"], preview["occurrences"])
        self.assertEqual(draft["collisions"], preview["collisions"])
        self.assert_coverage(draft, "available", (29, 30))
        self.assertEqual(self.database.read_bytes(), before)

    def test_maintenance_and_later_occurrences_not_checked(self):
        schedule = self.add_schedule(
            "Under maintenance",
            maintenance={
                "starts_at": iso(START + 29 * DAY),
                "ends_at": iso(START + 30 * DAY),
            },
        )
        self.add_schedule("Peer")
        preview = self.schedules.preview(schedule["id"], START, 3)
        self.assert_coverage(preview, "available", (30,))
        self.assertEqual(preview["maintenance_occurrences"], [iso(START + 29 * DAY)])
        later = self.add_schedule("After horizon", start=START + 30 * DAY)
        preview = self.schedules.preview(later["id"], START, 1)
        self.assert_coverage(preview, "available")
        self.assertEqual(preview["occurrences"], [iso(START + 31 * DAY)])
        self.assertEqual(preview["collisions"], [])

    def test_not_applicable_and_unavailable_are_distinct(self):
        paused = self.add_schedule("Paused", enabled=False)
        active = self.add_schedule("Needs review")
        with self.store.connect() as db:
            db.execute(
                "UPDATE schedules SET pause_reason='Review' WHERE id=?",
                (active["id"],),
            )
        for schedule in (paused, active):
            preview = self.schedules.preview(schedule["id"], START, 3)
            self.assert_coverage(preview, "not_applicable")
            self.assertEqual(preview["collisions"], [])

        for payload, expected in (
            ({"template_id": "fixture", "enabled": False}, "not_applicable"),
            ({"template_id": "unknown"}, "unavailable"),
        ):
            for edit in (
                {},
                {"schedule_id": paused["id"], "version": paused["version"]},
            ):
                preview = self.schedules.preview_draft(
                    {"rule": RULE, "count": 3} | payload | edit, START
                )
                self.assert_coverage(preview, expected)
                self.assertEqual(preview["collisions"], [])

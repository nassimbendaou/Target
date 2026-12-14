"""Compatibility and execution of multiple calendar slots on one schedule."""

import shutil
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path

from backend.catalog import JobCatalog
from backend.jobs import TargetApp
from backend.schedules import iso, next_after, validate_rule


def epoch(text):
    return int(datetime.fromisoformat(text + "+00:00").timestamp())


def slot(ordinal, weekday, time):
    return {"ordinal": ordinal, "weekday": weekday, "time": time}


def monthly(*slots, zone="UTC"):
    return {"frequency": "monthly_weekday", "timezone": zone, "slots": list(slots)}


class MultiSlotCalendarTest(unittest.TestCase):
    def assert_next(self, rule, before, expected):
        self.assertEqual(next_after(rule, epoch(before)), epoch(expected))

    def test_multiple_ordinal_weekdays_and_two_times_on_same_day(self):
        rule = monthly(
            slot(2, 4, "16:30"),
            slot(1, 2, "17:45"),
            slot(1, 2, "09:00"),
            zone="Europe/Paris",
        )
        self.assert_next(rule, "2026-04-06T09:00", "2026-04-07T07:00")
        self.assert_next(rule, "2026-04-07T07:00", "2026-04-07T15:45")
        self.assert_next(rule, "2026-04-07T15:45", "2026-04-09T14:30")
        self.assert_next(rule, "2026-04-09T14:30", "2026-05-05T07:00")

    def test_fourth_and_last_overlap_only_when_they_land_at_the_same_instant(self):
        slots = monthly(slot(4, 4, "09:00"), slot(-1, 4, "09:00"), slot(-1, 4, "10:00"))
        self.assert_next(slots, "2026-02-25T09:00", "2026-02-26T09:00")
        self.assert_next(slots, "2026-02-26T09:00", "2026-02-26T10:00")
        self.assert_next(slots, "2026-02-26T10:00", "2026-03-26T09:00")
        self.assert_next(slots, "2026-04-23T09:00", "2026-04-30T09:00")

    def test_daylight_saving_gaps_and_folds_are_resolved_per_slot(self):
        slots = monthly(slot(-1, 7, "02:30"), slot(-1, 7, "03:30"), zone="Europe/Paris")
        self.assert_next(slots, "2026-03-28T22:00", "2026-03-29T01:30")
        self.assert_next(slots, "2026-10-24T22:00", "2026-10-25T00:30")
        self.assert_next(slots, "2026-10-25T00:30", "2026-10-25T02:30")
        self.assert_next(slots, "2026-10-25T01:15", "2026-10-25T02:30")

    def test_valid_slots_are_sorted_and_exact_duplicates_are_canonicalized(self):
        first = slot(1, 2, "09:00")
        second = slot(2, 4, "16:30")
        rule = monthly(second, first, second, first)
        self.assertEqual(validate_rule(rule), monthly(first, second))
        self.assertEqual(
            len(
                validate_rule(monthly(*[slot(1, 2, f"{i:02d}:00") for i in range(12)]))[
                    "slots"
                ]
            ),
            12,
        )

    def test_rejects_empty_oversized_and_malformed_slots(self):
        valid = slot(1, 2, "09:00")
        invalid = [
            monthly(),
            monthly(*([valid] * 13)),
            monthly(slot(True, 2, "09:00")),
            monthly(slot(5, 2, "09:00")),
            monthly(slot(1, 2.0, "09:00")),
            monthly(slot(1, 2, "24:00")),
            monthly(valid | {"template_id": "unapproved"}),
            monthly(valid) | valid,
            monthly(valid) | {"timezone": "not-a-zone"},
        ]
        for spec in invalid:
            with self.subTest(spec=spec), self.assertRaises(ValueError):
                validate_rule(spec)


class MultiSlotScheduleTest(unittest.TestCase):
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

    def save(self, recurrence, at, **changes):
        settings = {
            "name": "Two monthly runs",
            "template_id": "local-connectivity",
            "enabled": True,
            "rule": recurrence,
        }
        id = changes.pop("schedule_id", None)
        return self.app.schedules.save(
            settings | changes,
            id,
            "update" if id else "create",
            at,
            self.app._resolve_template,
        )

    def test_upgrading_a_legacy_rule_keeps_the_same_due_occurrence(self):
        at = epoch("2026-04-06T00:00")
        first = slot(1, 2, "09:00")
        legacy = {"frequency": "monthly_weekday", "timezone": "UTC", **first}
        record = self.save(legacy, at)
        self.assertEqual(record["rule"], legacy)
        due = epoch("2026-04-07T09:00")
        self.assertEqual(record["next_run_at"], iso(due))
        rewritten = self.save(
            monthly(first),
            due + 2,
            schedule_id=record["id"],
            version=record["version"],
            name="Updated label",
        )
        self.assertEqual(rewritten["next_run_at"], iso(due))
        self.assertEqual(rewritten["rule"]["slots"], [first])

    def test_two_monthly_slots_on_same_schedule_launch_independently_only_once(self):
        before = epoch("2026-04-06T00:00")
        first = epoch("2026-04-07T09:00")
        second = epoch("2026-04-09T16:30")
        saved = self.save(monthly(slot(1, 2, "09:00"), slot(2, 4, "16:30")), before)

        for due in (first, second):
            self.app.tick_schedules(due + 1, before)
            self.app.tick_schedules(due + 2, before)
            state = self.app.schedules.list()[0]
            job_id = state["last_job_id"]
            self.assertEqual(state["id"], saved["id"])
            self.assertEqual(state["last_occurrence_at"], iso(due))
            deadline = time.monotonic() + 8
            while (
                time.monotonic() < deadline and not self.app.job(job_id)["finished_at"]
            ):
                time.sleep(0.025)
            job = self.app.job(job_id)
            self.assertEqual(job["status"], "succeeded", job["output"])
            self.assertEqual(job["template"]["target_hosts"], ["localhost"])
            self.assertEqual(job["events"][0]["actor"]["sub"], saved["id"])
            self.assertEqual(job["events"][0]["actor"]["scheduled_for"], iso(due))
            self.assertIn("Verify Python module execution", job["output"])
        self.assertEqual(len(self.app.jobs()), 2)
        self.assertEqual(
            self.app.schedules.list()[0]["next_run_at"], "2026-05-05T09:00:00+00:00"
        )

    def test_collision_at_worker_entry_creates_one_job_and_advances_past_it(self):
        before = epoch("2026-02-24T00:00")
        at = epoch("2026-02-26T09:00")
        self.save(monthly(slot(4, 4, "09:00"), slot(-1, 4, "09:00")), before)
        self.app.tick_schedules(at + 1, before)
        self.app.tick_schedules(at + 2, before)
        self.assertEqual(len(self.app.jobs()), 1)
        self.assertEqual(
            self.app.schedules.list()[0]["next_run_at"], "2026-03-26T09:00:00+00:00"
        )

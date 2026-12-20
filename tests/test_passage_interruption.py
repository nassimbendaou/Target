"""Interruption evidence cannot distinguish shutdown from startup recovery."""

import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from backend.passages import search
from backend.schedules import ScheduleStore, iso
from backend.storage import JobStore, record_event


class InterruptionPassageTests(unittest.TestCase):
    def test_orderly_and_recovered_interruptions_project_only_the_recorded_event(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "target.sqlite3"
            store = JobStore(database)
            ScheduleStore(store, None)
            schedule_id = f"schedule-{uuid4()}"
            orderly, recovered = str(uuid4()), str(uuid4())
            due = 1774684800
            with store.connect() as db:
                db.execute(
                    """INSERT INTO schedules (
                        id, name, template_id, template_name, spec,
                        approved_revision, enabled, version
                    ) VALUES (?, 'Synthetic', 'local-smoke', 'Synthetic', '{}', '', 0, 1)""",
                    (schedule_id,),
                )
                db.executemany(
                    "INSERT INTO jobs (id, status, created_at, output) VALUES (?, ?, ?, ?)",
                    (
                        (orderly, "failed", iso(due), "Orderly stop output"),
                        (recovered, "running", iso(due + 86400), "Recovery output"),
                    ),
                )
                record_event(db, orderly, "interrupted")
                db.executemany(
                    """INSERT INTO schedule_journal
                       (schedule_id, scheduled_for, recorded_at, decision, job_id)
                       VALUES (?, ?, ?, 'enqueued', ?)""",
                    (
                        (schedule_id, due, due, orderly),
                        (schedule_id, due + 86400, due + 86400, recovered),
                    ),
                )

            # A fresh JobStore records its real startup recovery event. No worker runs.
            restarted = JobStore(database)
            with restarted.connect() as db:
                event_ids = {
                    row["job_id"]: row["id"]
                    for row in db.execute(
                        "SELECT id, job_id FROM job_events WHERE event = 'interrupted'"
                    )
                }
            self.assertEqual(set(event_ids), {orderly, recovered})
            before = database.read_bytes()
            for scheduled_for, job_id in ((due, orderly), (due + 86400, recovered)):
                for query in ("interrupted", "interrompu", "recovery", "redémarrage"):
                    with self.subTest(job_id=job_id, query=query):
                        result = search(
                            restarted,
                            schedule_id,
                            {"scheduled_for": iso(scheduled_for), "query": query},
                        )
                        self.assertEqual(
                            result,
                            {
                                "mode": "lexical",
                                "passages": [
                                    {
                                        "kind": "run_event",
                                        "title": "Run interrupted",
                                        "text": "Target recorded this run as interrupted.",
                                        "job_id": job_id,
                                        "event_id": event_ids[job_id],
                                    }
                                ],
                            },
                        )
            self.assertEqual(database.read_bytes(), before)

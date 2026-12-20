import json
from pathlib import Path
import unittest

from experiments.start_reference_v1.scorer import IDENTITY_FIELDS, score

FIXTURE = json.loads(
    (
        Path(__file__).resolve().parents[1]
        / "experiments"
        / "start_reference_v1"
        / "fixture.json"
    ).read_text(encoding="utf-8")
)


class StartProofRegression(unittest.TestCase):
    def test_exact_and_independent_neighbors(self):
        self.assertEqual(FIXTURE["schema"], "target.synthetic-start-reference.v1")
        expected = FIXTURE["expected"]
        changed = {}
        for case in FIXTURE["cases"]:
            with self.subTest(case=case["id"]):
                offered = case["offered"]
                self.assertEqual(score(expected, offered), case["result"])
                if case["result"] == "wrong_proof":
                    self.assertEqual(score(offered, offered), "exact")
                    changed[case["id"]] = {
                        field
                        for field in IDENTITY_FIELDS
                        if expected[field] != offered[field]
                    }
        for field in ("schedule_id", "scheduled_for", "job_id", "event_id"):
            self.assertEqual(changed.get(f"changed_{field}"), {field})
        self.assertEqual(
            changed.get("coherent_neighbor"), {"scheduled_for", "job_id", "event_id"}
        )

    def test_schema_errors_are_not_abstentions_or_comparisons(self):
        expected = FIXTURE["expected"]
        invalid = (
            {},
            expected | {"kind": "STOP"},
            expected | {"schedule_id": expected["job_id"]},
            expected | {"job_id": "not-a-uuid"},
            expected | {"job_id": "A0000000-0000-4000-8000-000000000010"},
            expected | {"event_id": True},
            expected | {"event_id": 0},
            expected | {"event_id": 2**53},
            expected | {"scheduled_for": "2026-12-20T08:30:00Z"},
            expected | {"scheduled_for": "2026-02-30T08:30:00+00:00"},
            expected | {"scheduled_for": "2026-12-20T08:30:00.000+00:00"},
            expected | {"extra": "arbitrary"},
        )
        for value in invalid:
            with self.subTest(value=value):
                self.assertEqual(score(expected, value), "schema_error")
                with self.assertRaises(ValueError):
                    score(value, None)

    def test_absence_of_trusted_proof(self):
        self.assertEqual(score(None, None), "abstain")
        self.assertEqual(score(None, FIXTURE["expected"]), "wrong_proof")

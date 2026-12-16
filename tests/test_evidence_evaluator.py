"""Contract checks for the standalone synthetic evidence evaluator."""

import json
import subprocess
import sys
import unittest
from pathlib import Path

from experiments.evidence_oracle.evaluator import evaluate, explain

ORACLE = Path("experiments/evidence_oracle/fixtures.json")
SCOPE = {"change": "c", "target": "t", "version": "v", "control": "k"}
CONFLICT = "contradictory_observations"


def observation(ref, **changes):
    return {
        **SCOPE,
        "id": ref,
        "measured_at": "2026-03-01T12:00:30.000000Z",
        "received_at": "2026-03-01T12:01:00Z",
        "result": "pass",
        **changes,
    }


def dossier(*observations, **changes):
    return {
        "scope": SCOPE,
        "ttl_s": 30,
        "change_end": "2026-03-01T12:00:00Z",
        "review_at": "2026-03-01T12:01:00Z",
        "ansible_status": "succeeded",
        "observations": list(observations),
        **changes,
    }


class EvidenceEvaluatorTest(unittest.TestCase):
    def test_exact_frozen_public_regression(self):
        for case in json.loads(ORACLE.read_text()):
            with self.subTest(case=case["id"]):
                supplied = case["input"]
                self.assertEqual(evaluate(supplied), case["expected"])
                flipped = supplied | {"observations": supplied["observations"][::-1]}
                self.assertEqual(explain(supplied), explain(flipped))

    def test_microsecond_boundary_and_missing(self):
        self.assertEqual(evaluate(dossier(observation("a")))["verdict"], "verified")
        self.assertEqual(
            evaluate(
                dossier(observation("b", measured_at="2026-03-01T12:00:29.999999Z"))
            ),
            {
                "verdict": "indeterminate",
                "reason": "observation_expired",
                "refs": ["b"],
            },
        )
        self.assertEqual(
            evaluate(dossier()),
            {"verdict": "indeterminate", "reason": "missing_observation", "refs": []},
        )

    def test_all_rejections_reported_and_do_not_revoke_admissible_evidence(self):
        wrong = observation(
            "a",
            change="old",
            target="other",
            measured_at="2026-03-01T12:00:00Z",
            result="fail",
        )
        current = observation("z")
        fail = observation("p", result="fail")
        result = explain(dossier(wrong, current))
        self.assertEqual(result["refs"], ["z"])
        self.assertEqual(result["verdict"], "verified")
        self.assertEqual(
            result["defects"],
            [
                {"reason": kind, "refs": ["a"]}
                for kind in (
                    "change_mismatch",
                    "target_mismatch",
                    "observation_not_after_change_end",
                    "observation_expired",
                )
            ],
        )
        self.assertEqual(
            evaluate(dossier(wrong, current, fail)),
            {"verdict": "conflict", "reason": CONFLICT, "refs": ["p", "z"]},
        )
        self.assertEqual(evaluate(dossier(fail))["verdict"], "failed")

    def test_malformed_dossier_does_not_yield_a_partial_verdict(self):
        for bad in (
            dossier(observation("a"), ttl_s=True),
            dossier(observation("a"), observation("a")),
            dossier(observation("a", received_at="2026-03-01T12:01:00+00:00")),
        ):
            with self.assertRaisesRegex(ValueError, "^Invalid evidence dossier$"):
                explain(bad)

    def test_cli_accepts_input_only_and_rejects_duplicate_keys_without_echo(self):
        args = [
            sys.executable,
            "-m",
            "experiments.evidence_oracle.evaluator",
            "--explain",
        ]
        good = subprocess.run(
            args,
            input=json.dumps(dossier()),
            text=True,
            capture_output=True,
            check=True,
        )
        self.assertEqual(json.loads(good.stdout), explain(dossier()))
        bad = subprocess.run(
            args,
            input='{"canary":true,"canary":false}',
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(
            (bad.returncode, bad.stdout, bad.stderr),
            (2, "", "Invalid evidence dossier\n"),
        )


if __name__ == "__main__":
    unittest.main()

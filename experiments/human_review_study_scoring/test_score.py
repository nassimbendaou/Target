import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from score import score

DIGEST = "d" * 64


def note(ident, kind="human_note"):
    return {
        "id": ident,
        "kind": kind,
        "source": "invented",
        "text": "synthetic",
        "qualifier": "",
    }


def case(ident, group, critical):
    return {
        "id": ident,
        "set": group,
        "field": "invented field",
        "title": "test row",
        "required_source": "invented",
        "context": "",
        "critical": critical,
        "annotations": [note("n1"), note("n2"), note("auto", "ai_sample")],
    }


def response(ident, decision, annotation, ms):
    return {
        "case_id": ident,
        "decision": decision,
        "annotation_id": annotation,
        "elapsed_ms": ms,
    }


class ScoreTests(unittest.TestCase):
    def setUp(self):
        self.design = {
            "cases": [
                case("toy-a1", "toy-a", False),
                case("toy-a2", "toy-a", True),
                case("toy-b1", "toy-b", False),
                case("toy-b2", "toy-b", False),
            ],
            "sequences": [
                {
                    "id": "toy",
                    "blocks": [
                        {"mode": "queue", "set": "toy-a"},
                        {"mode": "control", "set": "toy-b"},
                    ],
                }
            ],
        }
        self.key = {
            "format": "target-review-study-key-v1",
            "design_sha256": DIGEST,
            "answers": [
                {"case_id": ident, "acceptable_annotation_ids": ["n1"] if has else []}
                for ident, has in (
                    ("toy-a1", False),
                    ("toy-a2", True),
                    ("toy-b1", True),
                    ("toy-b2", True),
                )
            ],
        }
        self.export = {
            "format": "target-review-study-v1",
            "synthetic": True,
            "signed": False,
            "sequence_id": "toy",
            "blocks": [
                {
                    "block_number": 1,
                    "elapsed_ms": 14,
                    "responses": [
                        response("toy-a2", "select_note", "n2", 7),
                        response("toy-a1", "abstain", None, 14),
                    ],
                },
                {
                    "block_number": 2,
                    "elapsed_ms": 21,
                    "responses": [
                        response("toy-b2", "select_note", "n1", 0),
                        response("toy-b1", "abstain", None, 21),
                    ],
                },
            ],
        }

    def run_score(self):
        return score(self.export, self.design, self.key, DIGEST)

    def test_accuracy_abstentions_and_block_time_stay_separate(self):
        a, b = self.run_score()["blocks"]
        self.assertEqual(
            (a["critical_unsupported_selections"], a["appropriate_abstentions"]), (1, 1)
        )
        self.assertEqual((b["accurate_selections"], b["avoidable_abstentions"]), (1, 1))
        self.assertEqual([a["completion_ms"], b["completion_ms"]], [14, 21])
        self.assertNotIn("sequence_id", self.run_score())
        self.assertNotIn("responses", a)

    def test_invalid_export_payloads(self):
        initial = copy.deepcopy(self.export)

        def first(x):
            return x["blocks"][0]["responses"][0]

        mutations = (
            lambda x: x.update(participant_id="fabricated"),
            lambda x: x.update(synthetic=1),
            lambda x: x.update(sequence_id="unknown"),
            lambda x: x["blocks"].pop(),
            lambda x: x["blocks"][0].update(block_number=True),
            lambda x: x["blocks"][0].update(elapsed_ms=None),
            lambda x: first(x).update(case_id="toy-b1"),
            lambda x: first(x).update(case_id="toy-a1"),
            lambda x: first(x).update(annotation_id="auto"),
            lambda x: first(x).update(annotation_id=None),
            lambda x: first(x).update(decision="abstain"),
            lambda x: first(x).update(elapsed_ms=14.1),
            lambda x: first(x).update(elapsed_ms=15),
            lambda x: first(x).update(elapsed_ms=None),
            lambda x: x["blocks"][0]["responses"].reverse(),
        )
        for index, mutate in enumerate(mutations):
            with self.subTest(index=index):
                self.export = copy.deepcopy(initial)
                mutate(self.export)
                with self.assertRaises(ValueError):
                    self.run_score()

    def test_decreasing_offsets_and_reordered_queue(self):
        first, second = self.export["blocks"][0]["responses"]
        first["elapsed_ms"], second["elapsed_ms"] = 11, 4
        with self.assertRaisesRegex(ValueError, "monotonic"):
            self.run_score()
        self.export["blocks"][0]["responses"] = [second, first]
        with self.assertRaisesRegex(ValueError, "queue order"):
            self.run_score()

    def test_key_revision_and_complete_key_fail_closed(self):
        for changes in (
            {"design_sha256": "a" * 64},
            {"answers": self.key["answers"][:-1]},
        ):
            with self.assertRaises(ValueError):
                score(self.export, self.design, self.key | changes, DIGEST)

    def test_cli_success_and_duplicate_fields_suppress_output(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            design, key, export = [
                home / f"{stem}.json" for stem in ("design", "key", "export")
            ]
            design.write_text(json.dumps(self.design))
            digest = hashlib.sha256(design.read_bytes()).hexdigest()
            key.write_text(json.dumps(self.key | {"design_sha256": digest}))
            export.write_text(json.dumps(self.export))
            cmd = [
                sys.executable,
                str(Path(__file__).with_name("score.py")),
                "--export",
                str(export),
                "--design",
                str(design),
                "--key",
                str(key),
            ]
            valid = subprocess.run(cmd, check=True, text=True, capture_output=True)
            self.assertEqual(json.loads(valid.stdout)["blocks"][0]["completion_ms"], 14)
            export.write_text(
                export.read_text().replace(
                    '"signed": false', '"signed": true, "signed": false'
                )
            )
            invalid = subprocess.run(cmd, check=False, text=True, capture_output=True)
            self.assertEqual(invalid.returncode, 2)
            self.assertEqual(invalid.stdout, "")

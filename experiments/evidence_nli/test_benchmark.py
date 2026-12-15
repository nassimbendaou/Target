"""Small development tests; independently written benchmark fixtures stay untouched."""

import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import Mock, patch

import benchmark
import local_nli

META = {"scope": "synthetic-local-example", "date": "2026-04-06"}
CLAIM = META | {"text": "The check finished."}
EVIDENCE = META | {"text": "Le contrôle est terminé."}


def item(claim=CLAIM, evidence=None):
    return {"claim": claim, "evidence": [EVIDENCE] if evidence is None else evidence}


class GuardTests(unittest.TestCase):
    def test_bad_scope_date_kind_or_text_never_enters_model(self):
        classifier = Mock(return_value="supported")
        cases = [
            item(CLAIM | {"scope": "a-real-host"}),
            item(CLAIM | {"date": "2026-02-29"}),
            item(CLAIM | {"date": "20260406"}),
            item(CLAIM, [EVIDENCE | {"scope": "synthetic-local-other"}]),
            item(CLAIM, [EVIDENCE | {"date": "2026-04-05"}]),
            item(CLAIM, [EVIDENCE | {"kind": "count"}]),
            item(CLAIM | {"kind": []}),
            item(CLAIM | {"text": "X" * 801}),
            item(CLAIM, [EVIDENCE | {"text": " " * 3}]),
            item(CLAIM, [EVIDENCE] * 9),
        ]
        for case in cases:
            self.assertEqual(benchmark.evaluate(case, classifier)[0], "unknown")
        classifier.assert_not_called()

    def test_structured_evidence_compares_value_without_model(self):
        classifier = Mock(
            side_effect=AssertionError("structured claims never call NLI")
        )
        status = META | {"kind": "status", "value": "succeeded"}
        failed = META | {"kind": "status", "facts": {"status": "failed"}}
        self.assertEqual(
            benchmark.evaluate(item(status, [failed]), classifier)[0], "contradicted"
        )
        self.assertEqual(
            benchmark.evaluate(
                item(status | {"value": "failed"}, [failed]), classifier
            )[0],
            "supported",
        )
        ambiguous = failed | {"facts": {"status": "succeeded"}}
        self.assertEqual(
            benchmark.evaluate(item(status, [failed, ambiguous]), classifier)[0],
            "unknown",
        )
        count = META | {"kind": "count", "value": 2}
        two = META | {"kind": "count", "facts": {"count": 2}}
        self.assertEqual(
            benchmark.evaluate(item(count, [two]), classifier)[0], "supported"
        )
        self.assertEqual(
            benchmark.evaluate(item(count | {"value": True}, [two]), classifier)[0],
            "unknown",
        )
        self.assertEqual(
            benchmark.evaluate(
                item(count, [two | {"facts": {"count": 2.0}}]), classifier
            )[0],
            "unknown",
        )
        self.assertEqual(
            benchmark.evaluate(
                item(count, [two | {"facts": {"count": -2}}]), classifier
            )[0],
            "unknown",
        )
        classifier.assert_not_called()

    def test_model_receives_only_exact_matching_qualitative_pair(self):
        classify = Mock(return_value="supported")
        case = item(CLAIM, [EVIDENCE | {"date": "2026-04-05"}, EVIDENCE])
        self.assertEqual(
            benchmark.evaluate(case), ("unknown", "qualitative_rules_abstain")
        )
        self.assertEqual(
            benchmark.evaluate(case, classify), ("supported", "nli_unanimous")
        )
        classify.assert_called_once_with(EVIDENCE["text"], CLAIM["text"])

    def test_model_votes_cannot_override_disagreement_or_uncertainty(self):
        for votes in (["contradicted", "supported"], ["supported", "unknown"]):
            classify = Mock(side_effect=votes)
            self.assertEqual(
                benchmark.evaluate(item(CLAIM, [EVIDENCE] * 2), classify)[0], "unknown"
            )

    def test_scores_and_errors_are_counted_without_hiding_abstentions(self):
        gold = ("supported", "unknown", "contradicted", "contradicted")
        predicted = ("contradicted", "supported", "unknown", "contradicted")
        self.assertEqual(
            benchmark.summarize(gold, predicted),
            {
                "cases": 4,
                "correct": 1,
                "supported": 1,
                "contradicted": 2,
                "unknown": 1,
                "false_confirmations": 1,
                "false_contradictions": 1,
                "actionable_abstentions": 1,
            },
        )
        result = benchmark.run(
            [
                item()
                | {"id": "test", "expected": {"verdict": "unknown"}, "category": "test"}
            ],
            "stub",
        )
        self.assertEqual(result["nli_status"], "not_run")
        self.assertIsNone(result["metrics"]["gated_nli"])

    def test_explicit_unavailable_adapter_retains_rules_and_no_partial_inference(self):
        fixture = [
            item()
            | {"id": "test", "expected": {"verdict": "unknown"}, "category": "test"}
        ]
        for factory_failure in (False, True):
            with self.subTest(factory_failure=factory_failure):
                stdout, stderr = StringIO(), StringIO()
                classifier = Mock(side_effect=RuntimeError("test prediction failure"))
                load = (
                    Mock(side_effect=ValueError("test artifact absent"))
                    if factory_failure
                    else Mock(return_value=classifier)
                )
                with (
                    patch.object(
                        benchmark, "read_fixture", return_value=(fixture, "stub")
                    ),
                    patch.object(local_nli, "LocalNLI", load),
                    redirect_stdout(stdout),
                    redirect_stderr(stderr),
                ):
                    self.assertEqual(benchmark.main(["--model-dir", "/missing"]), 2)
                result = json.loads(stdout.getvalue())
                self.assertEqual(result["nli_status"], "unavailable")
                self.assertIsNone(result["metrics"]["gated_nli"])
                self.assertEqual(result["metrics"]["rules"]["all"]["unknown"], 1)
                self.assertNotIn("gated_nli", result["rows"][0])
                self.assertIn("NLI unavailable", stderr.getvalue())


class AdapterTests(unittest.TestCase):
    def test_scores_follow_pinned_label_order_and_abstention_threshold(self):
        for scores, expected in (
            ([0.95, 0.02, 0.03], "supported"),
            ([0.02, 0.95, 0.03], "unknown"),
            ([0.02, 0.03, 0.95], "contradicted"),
            ([0.89, 0.05, 0.06], "unknown"),
            ([float("nan"), 0.05, 0.95], "unknown"),
            ([0.99, 0.01], "unknown"),
        ):
            self.assertEqual(local_nli.verdict(scores), expected)

    def test_missing_extra_or_mutated_model_is_rejected_before_ml_import(self):
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root)
            checksum = (
                "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
            )
            with patch.dict(
                local_nli.ARTIFACTS, {"model.safetensors": checksum}, clear=True
            ):
                with self.assertRaises(ValueError):
                    local_nli.verify_artifacts(directory)
                path = directory / "model.safetensors"
                path.touch()
                local_nli.verify_artifacts(directory)
                extra = directory / "pytorch_model.bin"
                extra.touch()
                with self.assertRaises(ValueError):
                    local_nli.verify_artifacts(directory)
                extra.unlink()
                path.write_bytes(b"unexpected")
                with self.assertRaises(ValueError):
                    local_nli.verify_artifacts(directory)

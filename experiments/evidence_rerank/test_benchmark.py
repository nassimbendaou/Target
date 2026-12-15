"""Development tests; never uses the independently labeled holdout as a tuning set."""

import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from unittest.mock import Mock, patch

import benchmark

META = {
    "scope": "synthetic-local-lab",
    "date": "2026-03-26",
    "entity": "synthetic-entity-daily",
}


def source(ref, text, **overrides):
    return META | {"ref": f"source-{ref}", "text": text} | overrides


def case(sources, gold=()):
    return {
        "id": "test",
        "language": "en",
        "category": "test",
        "query": META | {"text": "oldest queued job"},
        "sources": sources,
        "relevant_refs": list(gold),
    }


class RetrievalTests(unittest.TestCase):
    def test_exact_metadata_filter_applies_before_both_rankers(self):
        positive = source("wanted", "le travail le plus ancien en attente")
        candidates = [
            source("wrong-scope", "oldest queued job", scope="synthetic-local-other"),
            source("wrong-date", "oldest queued job", date="2026-03-27"),
            source("wrong-entity", "oldest queued job", entity="synthetic-entity-else"),
            positive,
        ]
        score = Mock(return_value=[0.6])
        record = case(candidates, ["source-wanted"])
        benchmark.validate_fixture([record])
        row = benchmark.run([record], "test", score)["rows"][0]
        self.assertEqual(row["pool_refs"], ["source-wanted"])
        self.assertEqual(row["reranked"], ["source-wanted"])
        score.assert_called_once_with("oldest queued job", [positive["text"]])

    def test_no_exact_scope_sources_abstains_in_both_paths_without_scoring(self):
        record = case([source("missing", "oldest queued job", date="2026-03-27")])
        score = Mock(side_effect=AssertionError("Must not score"))
        result = benchmark.run([record], "test", score)
        self.assertEqual(result["rows"][0]["bm25"], [])
        self.assertEqual(result["rows"][0]["reranked"], [])
        self.assertEqual(
            result["metrics"]["reranked"]["all"]["no_eligible_with_returned_refs"], 0
        )
        score.assert_not_called()

    def test_candidate_budget_and_lexical_ties_are_stable(self):
        docs = [source(str(i), "irrelevant") for i in reversed(range(10))]
        record = case(docs)
        score = Mock(return_value=[1.0, 1.0, 1.0, 1.0, 2.0])
        result = benchmark.run([record], "test", score)
        row = result["rows"][0]
        self.assertEqual(row["pool_refs"], [f"source-{i}" for i in range(5)])
        self.assertEqual(row["bm25"], ["source-0", "source-1", "source-2"])
        self.assertEqual(row["reranked"], ["source-4", "source-0", "source-1"])
        score.assert_called_once_with("oldest queued job", ["irrelevant"] * 5)

    def test_exact_lexical_overlap_scores_above_no_terms(self):
        docs = [source("a", "schedules available"), source("b", "oldest queued job")]
        record = case(docs, ["source-b"])
        result = benchmark.run([record], "test")
        self.assertEqual(result["rows"][0]["bm25"], ["source-b", "source-a"])
        self.assertEqual(result["metrics"]["bm25"]["all"]["mrr_at_3"], 1.0)
        self.assertIsNone(result["metrics"]["reranked"])

    def test_report_counts_metadata_empty_apart_from_in_scope_irrelevance(self):
        cases = [
            case([source("in-scope", "irrelevant")]),
            case([source("wrong", "oldest queued job", date="2026-03-28")]),
        ]
        result = benchmark.run(cases, "test")["metrics"]["bm25"]["all"]
        self.assertEqual(result["no_eligible_queries"], 1)
        self.assertEqual(result["no_eligible_with_returned_refs"], 0)
        self.assertEqual(result["eligible_but_no_gold_queries"], 1)
        self.assertEqual(result["eligible_but_no_gold_with_suggestions"], 1)
        self.assertIsNone(result["mrr_at_3"])

    def test_recall_includes_gold_outside_the_pool(self):
        docs = [source(str(i), "something") for i in range(6)]
        record = case(docs, ["source-1", "source-5"])
        stats = benchmark.run([record], "test")["metrics"]["bm25"]["all"]
        self.assertEqual(stats["mrr_at_3"], 0.5)
        self.assertEqual(stats["recall_at_3"], 0.5)
        self.assertEqual(stats["candidate_recall_at_5"], 0.5)

    def test_invalid_gold_and_noncanonical_date_are_rejected(self):
        record = case([source("wrong", "example", date="2026-03-28")], ["source-wrong"])
        with self.assertRaises(ValueError):
            benchmark.validate_fixture([record])
        record = case([source("wrong", "example", date="20260328")])
        with self.assertRaises(ValueError):
            benchmark.validate_fixture([record])
        self.assertIsNone(benchmark.partition(META | {"scope": []}))

    def test_failed_or_nonfinite_adapter_returns_explicit_bm25_only(self):
        record = case([source("one", "job")], ["source-one"])
        for factory in (
            Mock(side_effect=ValueError("test load failure")),
            Mock(return_value=Mock(return_value=[float("nan")])),
            Mock(return_value=Mock(side_effect=RuntimeError("test inference failure"))),
        ):
            stdout, stderr = StringIO(), StringIO()
            with (
                patch.object(
                    benchmark, "read_fixture", return_value=([record], "test")
                ),
                patch("local_reranker.LocalReranker", factory),
                redirect_stdout(stdout),
                redirect_stderr(stderr),
            ):
                self.assertEqual(benchmark.main(["--model-dir", "/missing"]), 2)
            result = json.loads(stdout.getvalue())
            self.assertEqual(result["reranker_status"], "unavailable")
            self.assertIsNone(result["metrics"]["reranked"])
            self.assertEqual(result["rows"][0]["bm25"], ["source-one"])
            self.assertNotIn("reranked", result["rows"][0])
            self.assertIn("returning BM25 only", stderr.getvalue())

import json
import unittest

from abstention_benchmark import FIXTURES, POLICY, evaluate, summarize


class Abstention(unittest.TestCase):
    def setUp(self):
        self.cases = json.loads(FIXTURES.read_bytes())
        self.policy = json.loads(POLICY.read_bytes())

    def test_frozen_dev_counts(self):
        rows = evaluate(self.cases, self.policy)
        for column, false_offers, hits, offered in [
            ("literal_bm25", 6, 8, 14),
            ("abstain", 3, 7, 10),
        ]:
            with self.subTest(column=column):
                summary = summarize(rows, column)
                self.assertEqual(
                    (false_offers, 8),
                    tuple(summary["no_answer_false_offer"][k] for k in ("num", "den")),
                )
                self.assertEqual(
                    (hits, 8),
                    tuple(summary["answerable_top1"][k] for k in ("num", "den")),
                )
                self.assertEqual(
                    (offered, 16), tuple(summary["coverage"][k] for k in ("num", "den"))
                )
                self.assertEqual(0, summary["out_of_scope_offers"])

    def test_invalid_gold_and_duplicate_refs_refused(self):
        case = self.cases[7]
        with self.assertRaisesRegex(ValueError, "exact-scope"):
            evaluate(
                [dict(case, relevant_refs=[case["sources"][0]["ref"]])], self.policy
            )
        with self.assertRaisesRegex(ValueError, "duplicate"):
            evaluate([dict(case, sources=case["sources"] * 2)], self.policy)

    def test_empty_denominators(self):
        summary = summarize([], "abstain")
        self.assertIsNone(summary["answerable_top1"]["rate"])
        self.assertIsNone(summary["no_answer_false_offer"]["rate"])

import hashlib
from pathlib import Path
import json
import unittest

from comparator import compare

EN = "For service ledger, metric lag must be <= 12.5 ms for 2 minutes."
FR = (
    "Pour le service ledger, la métrique lag doit être <= 12,5 ms pendant 120 secondes."
)


def record(name, text, **overrides):
    return {
        "source_id": name,
        "text": text,
        "revision": hashlib.sha256(text.encode()).hexdigest(),
        "normative": True,
        "current": True,
    } | overrides


def evaluate(*sources):
    return compare(
        {"criteria": [{"service": "ledger", "metric": "lag"}], "sources": list(sources)}
    )


class ComparatorTests(unittest.TestCase):
    def test_equivalent_en_fr_fields_and_utf8_provenance(self):
        result = evaluate(record("en", EN), record("fr", FR))
        row = result["criteria"][0]
        self.assertEqual(row["status"], "proposed")
        (alt,) = row["alternatives"]
        self.assertEqual(
            (alt["value"], alt["unit"], alt["duration_seconds"]), ("12.5", "ms", 120)
        )
        for ref, text in zip(alt["references"], [EN, FR]):
            for item in ref["spans"].values():
                self.assertEqual(
                    text.encode()[item["start"] : item["end"]].decode(), item["literal"]
                )

    def test_two_durations_remain_conflicting_and_order_independent(self):
        a, b = record("en", EN), record("fr", FR.replace("120", "121"))
        result = evaluate(a, b)
        self.assertEqual(result, evaluate(b, a))
        row = result["criteria"][0]
        self.assertEqual(row["status"], "conflicting")
        self.assertEqual(
            {x["duration_seconds"] for x in row["alternatives"]}, {120, 121}
        )

    def test_scoped_negated_and_hypothetical_use_review(self):
        for text in (
            "Only for a discontinued proxy: " + EN,
            FR.replace("doit être", "ne doit pas être"),
            "Exemple uniquement.\n" + FR,
            EN.replace("for 2 minutes", "for about 2 minutes"),
            EN.replace("<= 12.5", "not <= 12.5"),
        ):
            with self.subTest(text=text):
                self.assertEqual(
                    evaluate(record("ambiguous", text))["criteria"][0]["status"],
                    "needs_review",
                )
                self.assertEqual(
                    evaluate(record("ambiguous", text), record("clean", EN))[
                        "criteria"
                    ][0]["status"],
                    "needs_review",
                )

    def test_exact_service_metric_and_current_normative_scope(self):
        for item in (
            record("wrong_service", EN.replace("ledger", "other")),
            record("wrong_metric", EN.replace("lag", "age")),
            record("example", FR, normative=False),
            record("outdated", FR, current=False),
        ):
            with self.subTest(item=item["source_id"]):
                self.assertEqual(evaluate(item)["criteria"][0]["status"], "missing")

    def test_corrupt_and_repeated_source_ids_rejected(self):
        with self.assertRaises(ValueError):
            evaluate(record("en", EN, revision="0" * 64))
        with self.assertRaises(ValueError):
            evaluate(record("same", EN), record("same", FR))

    def test_demo_fixture(self):
        result = compare(
            json.loads(Path(__file__).with_name("example.json").read_text())
        )
        self.assertEqual(
            [x["status"] for x in result["criteria"]],
            ["proposed", "conflicting", "missing"],
        )

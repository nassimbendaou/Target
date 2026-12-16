import hashlib
import unittest

from verifier import evaluate, verify_span


def source(ident, text, **overrides):
    return {
        "source_id": ident,
        "revision": hashlib.sha256(text.encode()).hexdigest(),
        "text": text,
        "normative": True,
        "eligible_current": True,
    } | overrides


def evidence(item, line, **overrides):
    start = item["text"].encode().index(line.encode())
    return {
        "source_id": item["source_id"],
        "revision": item["revision"],
        "criterion_id": "latency",
        "literal": line,
        "start": start,
        "end": start + len(line.encode()),
    } | overrides


class VerifierTests(unittest.TestCase):
    def setUp(self):
        self.line = "requirement latency: <= 10 ms"
        self.a = source("scope", self.line + "\n")
        self.proof = evidence(self.a, self.line)

    def evaluate(self, sources, candidates):
        return evaluate(
            {"criteria": ["latency"], "sources": sources, "candidates": candidates}
        )["criteria"][0]

    def test_exact_bytes_and_literal(self):
        self.assertEqual(self.evaluate([self.a], [self.proof])["status"], "proposed")
        for changed in (
            {"start": self.proof["start"] - 1},
            {"literal": "requirement latency: <= 15 ms"},
            {"revision": "0" * 64},
        ):
            self.assertEqual(
                self.evaluate([self.a], [self.proof | changed])["status"], "missing"
            )
        self.assertEqual(
            self.evaluate([self.a | {"text": self.a["text"] + "x"}], [self.proof])[
                "status"
            ],
            "missing",
        )

    def test_missing_example_and_non_current(self):
        self.assertEqual(self.evaluate([self.a], [])["status"], "missing")
        for change in ({"normative": False}, {"eligible_current": False}):
            self.assertEqual(
                self.evaluate([self.a | change], [self.proof])["status"], "missing"
            )
        example = source("ex", "Example: " + self.line)
        self.assertEqual(
            self.evaluate([example], [evidence(example, self.line)])["status"],
            "missing",
        )

    def test_independent_conflicting_thresholds_retained(self):
        line2 = "requirement latency: <= 20 ms"
        second = source("security", line2)
        other = evidence(second, line2)
        output = self.evaluate([self.a, second], [self.proof, other])
        self.assertEqual(output, self.evaluate([second, self.a], [other, self.proof]))
        self.assertEqual(output["status"], "conflicting")
        self.assertEqual({alt["value"] for alt in output["alternatives"]}, {"10", "20"})

    def test_natural_language_integrity_not_semantic_approval(self):
        line = "Le seuil indicatif n'est pas de 10 ms."
        item = source("natural", line)
        candidate = evidence(item, line)
        self.assertEqual(verify_span(item, candidate), line)
        self.assertEqual(self.evaluate([item], [candidate])["status"], "needs_review")

    def test_multiline_prose_matches_integrity_but_never_proposes(self):
        for prefix in (
            "Do not use the example below.",
            "Only for discontinued staging environment:",
            "Équipe 😀",
        ):
            with self.subTest(prefix=prefix):
                item = source("doc", prefix + "\n" + self.line + "\n")
                candidate = evidence(item, self.line)
                self.assertEqual(verify_span(item, candidate), self.line)
                self.assertEqual(
                    self.evaluate([item], [candidate])["status"], "needs_review"
                )
        for suffix in ("\n\n", "\r\n", "\nprose"):
            with self.subTest(suffix=suffix):
                item = source("doc", self.line + suffix)
                candidate = evidence(item, self.line)
                self.assertNotEqual(
                    self.evaluate([item], [candidate])["status"], "proposed"
                )

    def test_duplicate_source_identifier_is_ambiguous(self):
        self.assertEqual(
            self.evaluate([self.a, self.a], [self.proof])["status"], "needs_review"
        )

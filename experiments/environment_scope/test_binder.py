import hashlib
import unittest

from experiments.environment_scope.binder import bind_scope
from experiments.typed_anchors.gate import typed_gate

TEXT = "Sur telemetry, freshness doit rester <= 9,5 s durant une fenêtre de 6 min."
SCOPE = {"service": "telemetry", "metric": "freshness", "environment": "staging"}
TOKENS = (
    ("service", "telemetry"),
    ("metric", "freshness"),
    ("operator", "<="),
    ("threshold_value", "9,5"),
    ("threshold_unit", "s"),
    ("duration_value", "6"),
    ("duration_unit", "min"),
)


def fresh_development_fixture():
    revision = hashlib.sha256(TEXT.encode()).hexdigest()
    record = {
        "source_id": "production.example-note",
        "revision": revision,
        "text": TEXT,
        "normative": True,
        "current": True,
    }
    cursor = 0
    anchors = {}
    for field, literal in TOKENS:
        start = TEXT.index(literal, cursor)
        cursor = start + len(literal)
        anchors[field] = {
            "start": len(TEXT[:start].encode()),
            "end": len(TEXT[:cursor].encode()),
            "literal": literal,
        }
    candidate = {
        "source_id": record["source_id"],
        "revision": revision,
        "anchors": anchors,
    }
    declaration = {
        "source_id": record["source_id"],
        "revision": revision,
        "environment": "staging",
    }
    return record, candidate, declaration


class ScopeTests(unittest.TestCase):
    def setUp(self):
        self.record, self.candidate, self.declaration = fresh_development_fixture()

    def evaluate(self, *, scope=SCOPE, declaration="use_fixture"):
        if declaration == "use_fixture":
            declaration = self.declaration
        return bind_scope(self.record, self.candidate, scope, declaration)

    def test_exact_environment_does_not_infer_from_source_name(self):
        baseline = typed_gate(self.record, self.candidate, SCOPE)
        self.assertEqual(baseline["status"], "consistent")
        self.assertEqual(self.evaluate(), baseline)

    def test_metadata_only_difference_passes_old_gate_but_not_wrapper(self):
        self.assertEqual(
            typed_gate(self.record, self.candidate, SCOPE)["status"], "consistent"
        )
        for different in ("development", "production"):
            self.assertEqual(
                self.evaluate(
                    declaration=self.declaration | {"environment": different}
                ),
                {"status": "needs_review", "reason": "environment_mismatch"},
            )

    def test_missing_environment_never_inferred_even_with_name(self):
        self.assertEqual(
            self.evaluate(declaration=None)["reason"], "source_environment_missing"
        )
        self.assertEqual(
            self.evaluate(declaration=self.declaration | {"environment": None})[
                "reason"
            ],
            "source_environment_missing",
        )
        self.assertEqual(
            self.evaluate(scope={"service": "telemetry", "metric": "freshness"})[
                "reason"
            ],
            "expected_environment_missing",
        )

    def test_bad_labels_never_normalized_even_when_equal(self):
        for label in (
            "unknown",
            "Staging",
            " staging",
            "staging ",
            "staging,production",
            True,
            ["staging"],
            {"id": "staging"},
            1,
            "",
        ):
            with self.subTest(label=label):
                self.assertEqual(
                    self.evaluate(
                        scope=SCOPE | {"environment": label},
                        declaration=self.declaration | {"environment": label},
                    )["reason"],
                    "expected_environment_unsupported",
                )
                self.assertEqual(
                    self.evaluate(
                        declaration=self.declaration | {"environment": label}
                    )["reason"],
                    "source_environment_unsupported",
                )

    def test_independent_declaration_requires_same_record_identity(self):
        for changes in ({"source_id": "other"}, {"revision": "0" * 64}):
            self.assertEqual(
                self.evaluate(declaration=self.declaration | changes)["reason"],
                "source_declaration_mismatch",
            )
        self.assertEqual(
            self.evaluate(declaration=self.declaration | {"alternate": "production"})[
                "reason"
            ],
            "source_declaration_unsupported",
        )

    def test_environment_match_does_not_replace_scope_and_role_checks(self):
        for key in ("service", "metric"):
            self.assertEqual(
                self.evaluate(scope=SCOPE | {key: "different"})["reason"],
                "scope_mismatch",
            )
        self.candidate["anchors"]["threshold_value"] = self.candidate["anchors"][
            "duration_value"
        ]
        self.assertEqual(self.evaluate()["reason"], "typed_anchor_mismatch")
        self.record["normative"] = False
        self.assertEqual(self.evaluate()["reason"], "ineligible_source")

import hashlib
import re
import unittest

from gate import byte_validation, typed_gate

SCOPE = {"service": "invoices", "metric": "settlement"}
EN = "On invoices, settlement must stay <= 5 s throughout a window of 5 s."
FR = "Sur invoices, settlement doit rester <= 8,25 s durant une fenêtre de 4 min."


def anchor(text, chars):
    start, end = chars
    return {
        "start": len(text[:start].encode()),
        "end": len(text[:end].encode()),
        "literal": text[start:end],
    }


def pair(text, values, **overrides):
    revision = hashlib.sha256(text.encode()).hexdigest()
    record = {
        "source_id": "draft",
        "revision": revision,
        "text": text,
        "normative": True,
        "current": True,
    } | overrides
    anchors = {}
    cursor = 0
    for field, literal in zip(
        (
            "service",
            "metric",
            "operator",
            "threshold_value",
            "threshold_unit",
            "duration_value",
            "duration_unit",
        ),
        values,
        strict=True,
    ):
        match = re.search(re.escape(literal), text[cursor:])
        offsets = match.start() + cursor, match.end() + cursor
        anchors[field] = anchor(text, offsets)
        cursor = offsets[1]
    return record, {"source_id": "draft", "revision": revision, "anchors": anchors}


COMMON = ("invoices", "settlement", "<=")
EN_TOKENS = (*COMMON, "5", "s", "5", "s")
FR_TOKENS = (*COMMON, "8,25", "s", "4", "min")


class GateTests(unittest.TestCase):
    def test_exact_en_fr_decimal_unicode_and_optional_lf(self):
        for text, values in ((EN, EN_TOKENS), (FR + "\n", FR_TOKENS)):
            with self.subTest(text=text):
                record, proposal = pair(text, values)
                self.assertIsNone(byte_validation(record, proposal))
                self.assertEqual(
                    typed_gate(record, proposal, SCOPE)["status"], "consistent"
                )

    def test_duplicate_tokens_do_not_allow_swapped_roles_or_fixup(self):
        record, proposal = pair(EN, EN_TOKENS)
        anchors = proposal["anchors"]
        old_threshold_num, old_threshold_unit = (
            anchors["threshold_value"],
            anchors["threshold_unit"],
        )
        anchors["threshold_value"] = anchors["duration_value"]
        anchors["duration_unit"] = old_threshold_unit
        self.assertIsNone(byte_validation(record, proposal))
        result = typed_gate(record, proposal, SCOPE)
        self.assertEqual(result["fields"], ["threshold_value", "duration_unit"])
        self.assertEqual(result["reason"], "typed_anchor_mismatch")
        self.assertNotEqual(proposal["anchors"]["threshold_value"], old_threshold_num)

    def test_substring_bytes_not_token_boundary(self):
        record, proposal = pair(FR, FR_TOKENS)
        proposal["anchors"]["threshold_value"] = anchor(
            FR, (FR.index("25"), FR.index("25") + 2)
        )
        self.assertIsNone(byte_validation(record, proposal))
        self.assertEqual(
            typed_gate(record, proposal, SCOPE)["fields"], ["threshold_value"]
        )

    def test_scope_and_normativity_beat_byte_correctness(self):
        for flags, scope, reason in (
            ({"normative": False}, SCOPE, "ineligible_source"),
            ({"current": False}, SCOPE, "ineligible_source"),
            ({}, SCOPE | {"service": "payments"}, "scope_mismatch"),
        ):
            with self.subTest(reason=reason):
                record, proposal = pair(EN, EN_TOKENS, **flags)
                self.assertIsNone(byte_validation(record, proposal))
                self.assertEqual(typed_gate(record, proposal, scope)["reason"], reason)

    def test_ambiguous_or_questionable_polarity_not_interpreted(self):
        for text, values in (
            ("Old example: " + EN, EN_TOKENS),
            (FR.replace("doit rester", "ne doit pas rester"), FR_TOKENS),
            (EN + "\n" + EN, EN_TOKENS),
            (FR.replace("4 min", "4 min ou 5 min"), FR_TOKENS),
        ):
            with self.subTest(text=text):
                record, proposal = pair(text, values)
                self.assertIsNone(byte_validation(record, proposal))
                self.assertEqual(
                    typed_gate(record, proposal, SCOPE)["reason"],
                    "unsupported_or_ambiguous_context",
                )

    def test_reject_changed_revision_and_utf8_interior(self):
        record, proposal = pair(FR, FR_TOKENS)
        self.assertEqual(
            typed_gate(record, proposal | {"revision": "0" * 64}, SCOPE)["reason"],
            "revision_mismatch",
        )
        inside = FR.encode().index("ê".encode()) + 1
        proposal["anchors"]["duration_unit"] = {
            "start": inside,
            "end": inside + 1,
            "literal": "",
        }
        self.assertEqual(
            typed_gate(record, proposal, SCOPE)["reason"], "invalid_utf8_boundary"
        )

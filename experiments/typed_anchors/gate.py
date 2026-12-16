"""Exact byte and typed role checks for isolated synthetic requirement records."""

import hashlib
import re

IDENT = r"[a-z][a-z0-9._-]{0,62}"
SCOPE = rf"(?P<service>{IDENT})"
METRIC = rf"(?P<metric>{IDENT})"
VAL = r"(?:0|[1-9][0-9]{0,7})(?:[.,][0-9]{1,6})?"
THRESHOLD = rf"(?P<operator><=|>=|=|<|>) (?P<threshold_value>{VAL}) (?P<threshold_unit>ms|s|%|MiB)"
DURATION = r"(?P<duration_value>[1-9][0-9]{0,5}) (?P<duration_unit>s|sec|secondes?|seconds?|min|minutes?)"
FORMS = (
    re.compile(
        rf"On {SCOPE}, {METRIC} must stay {THRESHOLD} throughout a window of {DURATION}\."
    ),
    re.compile(
        rf"Sur {SCOPE}, {METRIC} doit rester {THRESHOLD} durant une fenêtre de {DURATION}\."
    ),
)
FIELDS = (
    "service",
    "metric",
    "operator",
    "threshold_value",
    "threshold_unit",
    "duration_value",
    "duration_unit",
)


def byte_validation(record, candidate):
    """Baseline: digest, source ID, exact nonempty UTF-8 fragments, no syntax."""
    if not isinstance(record, dict) or not isinstance(candidate, dict):
        return "invalid_input"
    source_id = record.get("source_id")
    text = record.get("text")
    if (
        not isinstance(source_id, str)
        or not source_id
        or candidate.get("source_id") != source_id
    ):
        return "source_mismatch"
    if not isinstance(text, str):
        return "invalid_source"
    try:
        raw = text.encode("utf-8")
    except UnicodeError:
        return "invalid_source"
    revision = hashlib.sha256(raw).hexdigest()
    if revision != record.get("revision") or revision != candidate.get("revision"):
        return "revision_mismatch"
    anchors = candidate.get("anchors")
    if not isinstance(anchors, dict) or set(anchors) != set(FIELDS):
        return "invalid_anchor_fields"
    for anchor in anchors.values():
        if not isinstance(anchor, dict):
            return "invalid_anchor"
        start, end, literal = (anchor.get(k) for k in ("start", "end", "literal"))
        if (
            type(start) is not int
            or type(end) is not int
            or not (0 <= start < end <= len(raw))
            or not isinstance(literal, str)
        ):
            return "invalid_anchor"
        try:
            if raw[start:end].decode("utf-8") != literal:
                return "byte_mismatch"
        except UnicodeError:
            return "invalid_utf8_boundary"
    return None


def typed_gate(record, candidate, scope):
    """Return consistency, not approval; never re-anchor a candidate."""
    if reason := byte_validation(record, candidate):
        return {"status": "needs_review", "reason": reason}
    if record.get("normative") is not True or record.get("current") is not True:
        return {"status": "needs_review", "reason": "ineligible_source"}
    if not isinstance(scope, dict) or not all(
        isinstance(scope.get(k), str) and re.fullmatch(IDENT, scope[k])
        for k in ("service", "metric")
    ):
        return {"status": "needs_review", "reason": "invalid_scope"}
    text = record["text"]
    sentence = text.removesuffix("\n")
    match = next((found for p in FORMS if (found := p.fullmatch(sentence))), None)
    if not match:
        return {"status": "needs_review", "reason": "unsupported_or_ambiguous_context"}
    if any(match[k] != scope[k] for k in ("service", "metric")):
        return {"status": "needs_review", "reason": "scope_mismatch"}
    invalid = []
    for field in FIELDS:
        start, end = match.span(field)
        expected = len(text[:start].encode()), len(text[:end].encode())
        proposed = candidate["anchors"][field]
        if (proposed["start"], proposed["end"]) != expected:
            invalid.append(field)
    if invalid:
        return {
            "status": "needs_review",
            "reason": "typed_anchor_mismatch",
            "fields": invalid,
        }
    return {"status": "consistent", "reason": "all_typed_anchors_exact"}

"""Explicit synthetic scope metadata checks wrapping, not changing, #48."""

from experiments.typed_anchors.gate import typed_gate

ENVIRONMENTS = frozenset({"development", "staging", "production"})


def _environment(envelope, role):
    if not isinstance(envelope, dict) or envelope.get("environment") is None:
        return None, f"{role}_environment_missing"
    value = envelope["environment"]
    if type(value) is not str or value not in ENVIRONMENTS:
        return None, f"{role}_environment_unsupported"
    return value, None


def bind_scope(record, candidate, scope, source_declaration):
    """Check two explicit environment labels, then run the original gate.

    The caller supplies trustworthy fixture metadata. Matching unverified
    declarations is not proof of real environment, authorization or truth.
    """
    for envelope, role in ((scope, "expected"), (source_declaration, "source")):
        _, reason = _environment(envelope, role)
        if reason:
            return {"status": "needs_review", "reason": reason}
    if set(source_declaration) != {"source_id", "revision", "environment"}:
        return {"status": "needs_review", "reason": "source_declaration_unsupported"}
    if not isinstance(record, dict) or any(
        not isinstance(source_declaration[name], str)
        or not source_declaration[name]
        or source_declaration[name] != record.get(name)
        for name in ("source_id", "revision")
    ):
        return {"status": "needs_review", "reason": "source_declaration_mismatch"}
    if scope["environment"] != source_declaration["environment"]:
        return {"status": "needs_review", "reason": "environment_mismatch"}
    return typed_gate(record, candidate, scope)

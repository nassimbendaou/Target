"""Offline-only benchmark over the bundled, synthetic Target evidence fixtures."""

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from datetime import date
from pathlib import Path

VERDICTS = ("supported", "contradicted", "unknown")
KINDS = {"qualitative", "status", "count"}
STATUSES = {
    "queued",
    "running",
    "cancelling",
    "succeeded",
    "failed",
    "timed_out",
    "cancelled",
}
SCOPE = re.compile(r"synthetic-local-[a-z0-9][a-z0-9-]{0,47}")
MAX_EVIDENCE = 8
MAX_TEXT = 800
MAX_CASES = 100
FIXTURE = Path(__file__).with_name("fixtures.json")


def scoped(record):
    if not isinstance(record, dict):
        return False
    scope, day = record.get("scope"), record.get("date")
    if (
        not isinstance(scope, str)
        or not SCOPE.fullmatch(scope)
        or not isinstance(day, str)
    ):
        return False
    try:
        return len(day) == 10 and date.fromisoformat(day).isoformat() == day
    except ValueError:
        return False


def safe_text(value):
    return isinstance(value, str) and 1 <= len(value.strip()) and len(value) <= MAX_TEXT


def fact(kind, value):
    if kind == "status":
        return isinstance(value, str) and value in STATUSES
    return type(value) is int and 0 <= value <= 1_000_000


def evaluate(case, classify=None):
    """Use deterministic guards before optional premise -> hypothesis classification."""
    claim, evidence = case.get("claim"), case.get("evidence")
    if (
        not scoped(claim)
        or not isinstance(evidence, list)
        or len(evidence) > MAX_EVIDENCE
    ):
        return "unknown", "invalid_metadata"
    kind = claim.get("kind", "qualitative")
    if not isinstance(kind, str) or kind not in KINDS:
        return "unknown", "invalid_claim_kind"

    candidates = [
        item
        for item in evidence
        if scoped(item)
        and item.get("kind", "qualitative") == kind
        and item["scope"] == claim["scope"]
        and item["date"] == claim["date"]
    ]
    if not candidates:
        return "unknown", "no_exact_scope_and_date_match"

    if kind != "qualitative":
        if not fact(kind, claim.get("value")):
            return "unknown", "invalid_structured_claim"
        values = set()
        for item in candidates:
            stated = item.get("facts")
            value = stated.get(kind) if isinstance(stated, dict) else None
            if not fact(kind, value):
                return "unknown", "invalid_structured_evidence"
            values.add(value)
        if len(values) != 1:
            return "unknown", "conflicting_structured_evidence"
        verdict = "supported" if claim["value"] in values else "contradicted"
        return verdict, "exact_structured_comparison"

    text = claim.get("text")
    if not safe_text(text) or not all(
        safe_text(item.get("text")) for item in candidates
    ):
        return "unknown", "invalid_qualitative_text"
    if classify is None:
        return "unknown", "qualitative_rules_abstain"
    votes = {classify(item["text"], text) for item in candidates}
    if votes == {"supported"}:
        return "supported", "nli_unanimous"
    if votes == {"contradicted"}:
        return "contradicted", "nli_unanimous"
    return "unknown", "nli_abstained_or_disagreed"


def read_fixture():
    raw = FIXTURE.read_bytes()
    if not 1 <= len(raw) <= 128_000:
        raise ValueError("Invalid bundled fixture size")
    cases = json.loads(raw)
    if not isinstance(cases, list) or not 1 <= len(cases) <= MAX_CASES:
        raise ValueError("Expected a bounded synthetic fixture array")
    ids = set()
    for case in cases:
        if not isinstance(case, dict):
            raise ValueError("Invalid synthetic fixture row")
        identifier = case.get("id")
        if (
            not isinstance(identifier, str)
            or not re.fullmatch(r"[a-zA-Z0-9_-]{1,72}", identifier)
            or identifier in ids
            or not isinstance(case.get("expected"), dict)
            or case["expected"].get("verdict") not in VERDICTS
            or not isinstance(case.get("category"), str)
            or not scoped(case.get("claim"))
            or not isinstance(case.get("evidence"), list)
            or not all(scoped(item) for item in case["evidence"])
        ):
            raise ValueError("Invalid synthetic fixture metadata")
        ids.add(identifier)
    return cases, hashlib.sha256(raw).hexdigest()


def summarize(gold, predicted):
    counts = Counter(predicted)
    pairs = list(zip(gold, predicted, strict=True))
    return {
        "cases": len(pairs),
        "correct": sum(expected == result for expected, result in pairs),
        **{label: counts[label] for label in VERDICTS},
        "false_confirmations": sum(
            result == "supported" and expected != result for expected, result in pairs
        ),
        "false_contradictions": sum(
            result == "contradicted" and expected != result
            for expected, result in pairs
        ),
        "actionable_abstentions": sum(
            result == "unknown" and expected != result for expected, result in pairs
        ),
    }


def run(cases, fixture_sha256, classify=None):
    rows = []
    for case in cases:
        row = {
            "id": case["id"],
            "category": case["category"],
            "kind": case["claim"].get("kind", "qualitative"),
            "expected": case["expected"]["verdict"],
            "rules": evaluate(case),
        }
        if classify is not None:
            row["gated_nli"] = evaluate(case, classify)
        rows.append(row)

    metrics = {}
    for branch in ("rules", "gated_nli"):
        if branch == "gated_nli" and classify is None:
            metrics[branch] = None
            continue
        metrics[branch] = {
            name: summarize(
                [row["expected"] for row in group], [row[branch][0] for row in group]
            )
            for name, group in (
                ("all", rows),
                ("qualitative", [row for row in rows if row["kind"] == "qualitative"]),
                ("structured", [row for row in rows if row["kind"] != "qualitative"]),
            )
        }
    return {
        "fixture_sha256": fixture_sha256,
        "nli_status": "measured" if classify is not None else "not_run",
        "metrics": metrics,
        "rows": rows,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--model-dir",
        type=Path,
        help="Local directory with only the three pinned artifacts",
    )
    args = parser.parse_args(argv)
    try:
        cases, digest = read_fixture()
    except (OSError, ValueError) as error:
        print(f"Experiment not run: {error}", file=sys.stderr)
        return 2

    exit_code = 0
    if args.model_dir is None:
        result = run(cases, digest)
    else:
        try:
            from local_nli import MODEL, REVISION, LocalNLI

            classify = LocalNLI(args.model_dir)
            result = run(cases, digest, classify)
            result["model"] = {
                "name": MODEL,
                "revision": REVISION,
                "pairs": classify.pairs,
            }
        except (OSError, ImportError, ValueError, RuntimeError) as error:
            # Do not keep partial predictions or silently substitute rules.
            result = run(cases, digest)
            result["nli_status"] = "unavailable"
            result["nli_error_type"] = type(error).__name__
            print(
                f"NLI unavailable; rules-only results follow: {error}", file=sys.stderr
            )
            exit_code = 2
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())

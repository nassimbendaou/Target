"""Offline evaluation of the synthetic occurrence-evidence policy."""

import argparse
import json
import re
import sys
from datetime import datetime

SCOPE = ("change", "target", "version", "control")
DOSSIER = {
    "change_end",
    "review_at",
    "ttl_s",
    "scope",
    "ansible_status",
    "observations",
}
OBSERVATION = {*SCOPE, "id", "measured_at", "received_at", "result"}
TIME = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?Z"
)
REASONS = (
    *(f"{name}_mismatch" for name in SCOPE),
    "observation_not_after_change_end",
    "observation_measured_after_receipt",
    "observation_after_review",
    "observation_expired",
)


def _check(ok):
    if not ok:
        raise ValueError("Invalid evidence dossier")


def _shape(value, keys):
    _check(type(value) is dict and value.keys() == keys)


def _identifier(value):
    return type(value) is str and bool(value.strip())


def _instant(value):
    _check(type(value) is str and TIME.fullmatch(value) is not None)
    try:
        return datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError:
        raise ValueError("Invalid evidence dossier") from None


def explain(dossier):
    """Return the decision and grouped reasons for rejected observations."""
    _shape(dossier, DOSSIER)
    scope = dossier["scope"]
    _shape(scope, set(SCOPE))
    _check(all(_identifier(value) for value in scope.values()))
    _check(type(dossier["ansible_status"]) is str)
    ttl = dossier["ttl_s"]
    _check(type(ttl) is int and ttl > 0)
    end = _instant(dossier["change_end"])
    review = _instant(dossier["review_at"])
    observations = dossier["observations"]
    _check(review >= end and type(observations) is list)
    rejected = {reason: [] for reason in REASONS}
    accepted = {"pass": [], "fail": []}
    seen = set()
    for observation in observations:
        _shape(observation, OBSERVATION)
        ref = observation["id"]
        outcome = observation["result"]
        _check(_identifier(ref) and ref not in seen)
        _check(all(_identifier(observation[name]) for name in SCOPE))
        _check(type(outcome) is str and outcome in ("pass", "fail"))
        seen.add(ref)
        measured = _instant(observation["measured_at"])
        received = _instant(observation["received_at"])
        age = review - measured
        age_us = (age.days * 86400 + age.seconds) * 1000000 + age.microseconds
        checks = (
            *(observation[name] != scope[name] for name in SCOPE),
            measured <= end,
            received < measured,
            received > review,
            age_us > ttl * 1000000,
        )
        if any(checks):
            for reason, failed in zip(REASONS, checks, strict=True):
                if failed:
                    rejected[reason].append(ref)
        else:
            accepted[outcome].append(ref)
    defects = [
        {"reason": reason, "refs": sorted(refs)}
        for reason, refs in rejected.items()
        if refs
    ]
    if accepted["pass"] and accepted["fail"]:
        verdict, reason = "conflict", "contradictory_observations"
        refs = sorted(accepted["pass"] + accepted["fail"])
    elif accepted["pass"]:
        verdict, reason = "verified", "matching_fresh_postchange_observation"
        refs = sorted(accepted["pass"])
    elif accepted["fail"]:
        verdict, reason = "failed", "matching_fresh_postchange_failure"
        refs = sorted(accepted["fail"])
    elif defects:
        verdict, reason, refs = (
            "indeterminate",
            defects[0]["reason"],
            defects[0]["refs"],
        )
    else:
        verdict, reason, refs = "indeterminate", "missing_observation", []
    return {"verdict": verdict, "reason": reason, "refs": refs, "defects": defects}


def evaluate(dossier):
    """Return only the frozen verdict contract, with no rejected-decoy profile."""
    result = explain(dossier)
    del result["defects"]
    return result


def _unique_object(items):
    result = dict(items)
    _check(len(result) == len(items))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--explain", action="store_true", help="include rejected-observation reasons"
    )
    args = parser.parse_args()
    try:
        dossier = json.load(sys.stdin, object_pairs_hook=_unique_object)
        result = explain(dossier) if args.explain else evaluate(dossier)
    except (ValueError, RecursionError):
        print("Invalid evidence dossier", file=sys.stderr)
        return 2
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())

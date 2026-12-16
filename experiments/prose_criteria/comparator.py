"""A literal, conservative synthetic EN/FR requirements comparator."""

import argparse
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
import sys

IDENT = r"[a-z][a-z0-9._-]{0,62}"
NUM = r"(?:0|[1-9][0-9]{0,8})(?:[.,][0-9]{1,6})?"
METRIC = rf"(?P<metric>{IDENT})"
SERVICE = rf"(?P<service>{IDENT})"
THRESHOLD = rf"(?P<value>{NUM}) (?P<unit>ms|s|%|MiB)"
DURATION = r"(?P<duration_value>[1-9][0-9]{0,5}) (?P<duration_unit>seconds?|minutes?|secondes?)"
OP = r"(?P<operator><=|>=|<|>|=)"
FORMS = (
    re.compile(
        rf"For service {SERVICE}, metric {METRIC} must be {OP} {THRESHOLD} for {DURATION}\."
    ),
    re.compile(
        rf"Pour le service {SERVICE}, la métrique {METRIC} doit être {OP} {THRESHOLD} pendant {DURATION}\."
    ),
)
FIELDS = (
    "service",
    "metric",
    "operator",
    "value",
    "unit",
    "duration_value",
    "duration_unit",
)


def identifier(value):
    return isinstance(value, str) and re.fullmatch(IDENT, value) is not None


def span(text, start, end):
    return {
        "start": len(text[:start].encode("utf-8")),
        "end": len(text[:end].encode("utf-8")),
        "literal": text[start:end],
    }


def compare(fixture):
    requested = fixture["criteria"]
    sources = fixture["sources"]
    if (
        not isinstance(requested, list)
        or not requested
        or not isinstance(sources, list)
    ):
        raise ValueError("Expected criteria and source arrays")
    pairs = []
    for item in requested:
        service, metric = item["service"], item["metric"]
        if (
            not identifier(service)
            or not identifier(metric)
            or (service, metric) in pairs
        ):
            raise ValueError("Invalid or duplicate criterion")
        pairs.append((service, metric))
    groups = {pair: {} for pair in pairs}
    review = []
    seen = set()
    for source in sources:
        name, revision, text = source["source_id"], source["revision"], source["text"]
        if not identifier(name) or name in seen:
            raise ValueError("Invalid or duplicate source")
        seen.add(name)
        if (
            not isinstance(text, str)
            or hashlib.sha256(text.encode("utf-8")).hexdigest() != revision
        ):
            raise ValueError("Source revision digest mismatch")
        if source.get("normative") is not True or source.get("current") is not True:
            continue
        record = text.removesuffix("\n")
        match = next((found for p in FORMS if (found := p.fullmatch(record))), None)
        if match is None:
            review.append(
                {"source_id": name, "revision": revision, "reason": "unsupported_prose"}
            )
            continue
        raw = match.groupdict()
        pair = raw["service"], raw["metric"]
        if pair not in groups:
            continue
        duration_seconds = int(raw["duration_value"]) * (
            60 if raw["duration_unit"].startswith("minute") else 1
        )
        value = format(Decimal(raw["value"].replace(",", ".")).normalize(), "f")
        key = raw["operator"], value, raw["unit"], duration_seconds
        groups[pair].setdefault(key, []).append(
            {
                "source_id": name,
                "revision": revision,
                "spans": {field: span(text, *match.span(field)) for field in FIELDS},
            }
        )

    rows = []
    for service, metric in pairs:
        group = groups[(service, metric)]
        alternatives = [
            {
                "operator": op,
                "value": val,
                "unit": unit,
                "duration_seconds": seconds,
                "references": sorted(refs, key=lambda ref: ref["source_id"]),
            }
            for (op, val, unit, seconds), refs in sorted(group.items())
        ]
        status = (
            "conflicting"
            if len(alternatives) > 1
            else "needs_review"
            if review
            else "proposed"
            if alternatives
            else "missing"
        )
        rows.append(
            {
                "service": service,
                "metric": metric,
                "status": status,
                "alternatives": alternatives,
            }
        )
    return {
        "criteria": rows,
        "review_sources": sorted(review, key=lambda ref: ref["source_id"]),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path)
    try:
        fixture = json.loads(parser.parse_args().fixture.read_text(encoding="utf-8"))
        result = compare(fixture)
    except (OSError, ValueError, TypeError, KeyError) as error:
        print(f"Invalid local fixture: {error}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

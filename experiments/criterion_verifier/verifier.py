"""Offline criterion verifier for trusted synthetic sources, not an approver."""

import argparse
import hashlib
import json
import sys
import re
from collections import defaultdict
from pathlib import Path

IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
DIGEST = re.compile(r"[0-9a-f]{64}")
THRESHOLD = re.compile(
    r"requirement ([A-Za-z0-9][A-Za-z0-9._-]{0,63}): "
    r"(<=|>=|<|>|=) ((?:0|[1-9][0-9]{0,8})(?:\.[0-9]{1,6})?) (ms|s|%|MiB)"
)


def _matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def verify_span(source, candidate):
    """Match UTF-8 bytes and full-line context without interpreting language."""
    if not isinstance(source, dict) or not isinstance(candidate, dict):
        return None
    source_id = source.get("source_id")
    revision = source.get("revision")
    if (
        not _matches(IDENTIFIER, source_id)
        or candidate.get("source_id") != source_id
        or not _matches(DIGEST, revision)
        or candidate.get("revision") != revision
        or source.get("normative") is not True
        or source.get("eligible_current") is not True
        or not isinstance(source.get("text"), str)
        or not isinstance(candidate.get("literal"), str)
    ):
        return None
    try:
        raw = source["text"].encode("utf-8")
        literal = candidate["literal"].encode("utf-8")
    except UnicodeError:
        return None
    start, end = candidate.get("start"), candidate.get("end")
    if (
        hashlib.sha256(raw).hexdigest() != revision
        or type(start) is not int
        or type(end) is not int
        or not (0 <= start < end <= len(raw))
        or raw[start:end] != literal
        or (start > 0 and raw[start - 1] != 10)
        or (end < len(raw) and raw[end] != 10)
        or b"\n" in literal
    ):
        return None
    return candidate["literal"]


def evaluate(ticket):
    """Return bounded-by-input source references; never mutate or take actions."""
    required = ticket["criteria"]
    if (
        not isinstance(required, list)
        or not required
        or not all(_matches(IDENTIFIER, x) for x in required)
        or len(set(required)) != len(required)
        or not isinstance(ticket["sources"], list)
        or not isinstance(ticket["candidates"], list)
    ):
        raise ValueError("Invalid fixture envelope")
    sources = defaultdict(list)
    for source in ticket["sources"]:
        if isinstance(source, dict) and _matches(IDENTIFIER, source.get("source_id")):
            sources[source["source_id"]].append(source)

    rows = []
    for criterion in required:
        alternatives = defaultdict(set)
        needs_review = False
        for candidate in ticket["candidates"]:
            if (
                not isinstance(candidate, dict)
                or candidate.get("criterion_id") != criterion
            ):
                continue
            source_id = candidate.get("source_id")
            available = sources[source_id] if _matches(IDENTIFIER, source_id) else []
            if len(available) != 1:
                if available:
                    needs_review = True
                continue
            line = verify_span(available[0], candidate)
            if line is None:
                continue
            match = THRESHOLD.fullmatch(line)
            if (
                match is None
                or match[1] != criterion
                or available[0]["text"] not in (line, line + "\n")
            ):
                needs_review = True
                continue
            value = match[3]
            if "." in value:
                value = value.rstrip("0").rstrip(".")
            key = (match[2], value, match[4])
            alternatives[key].add(
                (
                    source_id,
                    candidate["revision"],
                    candidate["start"],
                    candidate["end"],
                    line,
                )
            )

        refs = [
            {
                "operator": operator,
                "value": value,
                "unit": unit,
                "references": [
                    {
                        "source_id": ident,
                        "revision": sha,
                        "start": start,
                        "end": end,
                        "literal": line,
                    }
                    for ident, sha, start, end, line in sorted(items)
                ],
            }
            for (operator, value, unit), items in sorted(alternatives.items())
        ]
        independently_different = (
            len(alternatives) > 1
            and len({item[0] for group in alternatives.values() for item in group}) > 1
        )
        status = (
            "conflicting"
            if independently_different
            else "needs_review"
            if needs_review or len(refs) > 1
            else "proposed"
            if refs
            else "missing"
        )
        rows.append({"criterion_id": criterion, "status": status, "alternatives": refs})
    return {"criteria": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path)
    args = parser.parse_args()
    try:
        result = evaluate(json.loads(args.fixture.read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError, KeyError) as error:
        print(f"Invalid local fixture: {error}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

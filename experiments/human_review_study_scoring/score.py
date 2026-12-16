"""Validate and score one unsigned, local study response export."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

EXPORT = "target-review-study-v1"
KEY = "target-review-study-key-v1"
MAX_BYTES = 4 * 1024 * 1024
MAX_SAFE = 2**53 - 1
TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}")


def fail(label):
    raise ValueError(label)


def exact(obj, keys, label):
    if not isinstance(obj, dict) or set(obj) != set(keys.split()):
        fail(f"{label}: unexpected fields")
    return obj


def array(value, label, *, allow_empty=False):
    if not isinstance(value, list) or (not value and not allow_empty):
        fail(f"{label}: expected array")
    return value


def token(value, label):
    if not isinstance(value, str) or not TOKEN.fullmatch(value):
        fail(f"{label}: invalid identifier")
    return value


def milliseconds(value):
    if type(value) is not int or not 0 <= value <= MAX_SAFE:
        fail("Invalid block-relative elapsed milliseconds")
    return value


def strict_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            fail("Duplicate JSON field")
        result[key] = value
    return result


def read_local(path):
    with path.open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        fail("Local input exceeds 4 MiB")
    return json.loads(
        raw.decode("utf-8"),
        object_pairs_hook=strict_object,
        parse_constant=lambda _: fail("Nonstandard JSON number"),
    ), hashlib.sha256(raw).hexdigest()


def design_index(design):
    exact(design, "cases sequences", "Public design")
    cases = {}
    for row in array(design["cases"], "Cases"):
        exact(
            row,
            "id set title field required_source context critical annotations",
            "Case",
        )
        ident = token(row["id"], "Case")
        group = token(row["set"], "Case set")
        if ident in cases or type(row["critical"]) is not bool:
            fail("Duplicate case or invalid critical flag")
        if any(
            not isinstance(row[k], str)
            for k in ("title", "field", "required_source", "context")
        ):
            fail("Invalid public presentation text")
        notes, seen = set(), set()
        for option in array(row["annotations"], "Annotations"):
            exact(option, "kind source text qualifier id", "Annotation")
            oid = token(option["id"], "Annotation")
            if oid in seen or option["kind"] not in ("human_note", "ai_sample"):
                fail("Duplicate annotation or unknown kind")
            if any(
                not isinstance(option[k], str) for k in ("source", "text", "qualifier")
            ):
                fail("Invalid annotation text")
            seen.add(oid)
            if option["kind"] == "human_note":
                notes.add(oid)
        cases[ident] = (group, row["critical"], notes)
    groups = {item[0] for item in cases.values()}
    sequences = {}
    for item in array(design["sequences"], "Sequences"):
        exact(item, "id blocks", "Sequence")
        ident = token(item["id"], "Sequence")
        if ident in sequences:
            fail("Duplicate sequence")
        modes, assigned, blocks = set(), set(), []
        for block in array(item["blocks"], "Design blocks"):
            exact(block, "mode set", "Design block")
            group = token(block["set"], "Assigned set")
            mode = block["mode"]
            if (
                mode not in ("queue", "control")
                or mode in modes
                or group not in groups
                or group in assigned
            ):
                fail("Invalid or duplicate assignment")
            assigned.add(group)
            modes.add(mode)
            order = [case for case, (gid, _, _) in cases.items() if gid == group]
            if mode == "queue":
                order.sort(key=lambda case: not cases[case][1])
            blocks.append((mode, order))
        if modes != {"queue", "control"} or assigned != groups:
            fail("Incomplete sequence")
        sequences[ident] = blocks
    return cases, sequences


def expected_notes(key, cases, digest):
    exact(key, "format design_sha256 answers", "Moderator key")
    if (
        key["format"] != KEY
        or key["design_sha256"] != digest
        or not isinstance(digest, str)
        or not re.fullmatch(r"[a-f0-9]{64}", digest)
    ):
        fail("Moderator key does not match exact public design")
    expected = {}
    for row in array(key["answers"], "Key answers"):
        exact(row, "case_id acceptable_annotation_ids", "Key answer")
        case = token(row["case_id"], "Key case")
        if case in expected or case not in cases:
            fail("Duplicate or unknown key case")
        selected = array(
            row["acceptable_annotation_ids"], "Acceptable IDs", allow_empty=True
        )
        allowed = {token(value, "Key annotation") for value in selected}
        if len(allowed) != len(selected) or not allowed <= cases[case][2]:
            fail("Duplicate or nonselectable key annotation")
        expected[case] = allowed
    if expected.keys() != cases.keys():
        fail("Incomplete moderator key")
    return expected


def score(export, design, key, design_digest):
    cases, sequences = design_index(design)
    expected = expected_notes(key, cases, design_digest)
    exact(export, "format synthetic signed sequence_id blocks", "Export")
    if (
        export["format"] != EXPORT
        or export["synthetic"] is not True
        or export["signed"] is not False
    ):
        fail("Not a neutral unsigned synthetic export")
    sequence = token(export["sequence_id"], "Export sequence")
    if sequence not in sequences:
        fail("Unassigned sequence")
    assignments = sequences[sequence]
    exported_blocks = array(export["blocks"], "Export blocks")
    if len(exported_blocks) != len(assignments):
        fail("Incomplete or extra export blocks")
    report = []
    for num, (block, (mode, order)) in enumerate(
        zip(exported_blocks, assignments, strict=True), 1
    ):
        exact(block, "block_number elapsed_ms responses", "Export block")
        if type(block["block_number"]) is not int or block["block_number"] != num:
            fail("Wrong block ordinal")
        duration = milliseconds(block["elapsed_ms"])
        responses = array(block["responses"], "Responses")
        if len(responses) != len(order):
            fail("Incomplete or extra block responses")
        summary = dict.fromkeys(
            (
                "accurate_selections",
                "unsupported_selections",
                "critical_unsupported_selections",
                "abstentions",
                "appropriate_abstentions",
                "avoidable_abstentions",
            ),
            0,
        )
        seen = []
        previous = -1
        for response in responses:
            exact(response, "case_id decision annotation_id elapsed_ms", "Response")
            case = token(response["case_id"], "Response case")
            if case not in order or case in seen:
                fail("Duplicate or unassigned response")
            seen.append(case)
            offset = milliseconds(response["elapsed_ms"])
            if not previous <= offset <= duration:
                fail("Response offsets must be monotonic and within block")
            previous = offset
            chosen = response["annotation_id"]
            if response["decision"] == "abstain" and chosen is None:
                summary["abstentions"] += 1
                summary[
                    "avoidable_abstentions"
                    if expected[case]
                    else "appropriate_abstentions"
                ] += 1
            elif (
                response["decision"] == "select_note"
                and token(chosen, "Selection") in cases[case][2]
            ):
                accurate = chosen in expected[case]
                summary[
                    "accurate_selections" if accurate else "unsupported_selections"
                ] += 1
                summary["critical_unsupported_selections"] += int(
                    not accurate and cases[case][1]
                )
            else:
                fail("Invalid response decision or nonselectable annotation")
        if mode == "queue" and seen != order:
            fail("Responses out of prescribed queue order")
        report.append(
            {
                "block_number": num,
                "layout": mode,
                "case_count": len(order),
                "completion_ms": duration,
                **summary,
            }
        )
    return {
        "format": "target-review-study-score-v1",
        "unsigned_self_report": True,
        "blocks": report,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export", type=Path, required=True)
    parser.add_argument("--design", type=Path, required=True)
    parser.add_argument("--key", type=Path, required=True)
    args = parser.parse_args()
    try:
        export, _ = read_local(args.export)
        design, digest = read_local(args.design)
        key, _ = read_local(args.key)
        print(json.dumps(score(export, design, key, digest), indent=2))
    except (OSError, ValueError, RecursionError):
        print(
            "Invalid local input: check the protocol, document shapes and exact design revision.",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

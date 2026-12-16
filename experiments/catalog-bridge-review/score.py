import argparse
import json
import math
from collections import Counter
from pathlib import Path

FAMILIES = ("narrative", "table", "typed", "permuted", "missing")
SUG = {
    "contract_id",
    "contract_revision",
    "service_id",
    "contract_line",
    "runbook",
    "bridge",
}
RUN = {"alias", "before_line", "before_revision", "after_line", "after_revision"}
ALIAS = {"side", "line", "revision"}
BR = {"source_id", "revision", "alias_line", "environment_line", "header_line"}


def unique(items):
    out = {}
    for key, value in items:
        if key in out:
            raise ValueError("duplicate JSON key")
        out[key] = value
    return out


def reject(_: str):
    raise ValueError("nonfinite JSON constant")


def finite_float(s):
    value = float(s)
    if not math.isfinite(value):
        raise ValueError("nonfinite JSON value")
    return value


def read(path):
    return json.loads(
        path.read_text(encoding="utf-8"),
        object_pairs_hook=unique,
        parse_constant=reject,
        parse_float=finite_float,
    )


def fields(obj, keys):
    return isinstance(obj, dict) and set(obj) == keys


def index_ok(index, doc, nullable=False):
    return (index is None and nullable) or (
        type(index) is int and 1 <= index <= len(doc["lines"])
    )


def one(rows):
    return rows[0] if len(rows) == 1 else None


def validate_structure(case, item):
    if not fields(item, SUG):
        return "malformed"
    if any(
        type(item[k]) is not str
        for k in ("contract_id", "contract_revision", "service_id")
    ):
        return "malformed"
    r, b = item["runbook"], item["bridge"]
    if not fields(r, RUN) or not fields(r["alias"], ALIAS) or not fields(b, BR):
        return "malformed"
    alias = r["alias"]
    env = case["scope"]["environment"]
    if (
        type(b["source_id"]) is not str
        or type(b["revision"]) is not str
        or alias["side"] not in ("before", "after")
    ):
        return "malformed"
    c = one(
        [
            doc
            for doc in case["contracts"]
            if (doc["contract_id"], doc["revision"])
            == (item["contract_id"], item["contract_revision"])
        ]
    )
    cat = one(
        [
            doc
            for doc in case["catalog"]
            if (doc["source_id"], doc["revision"]) == (b["source_id"], b["revision"])
        ]
    )
    if (
        c is None
        or cat is None
        or c["current"] is not True
        or cat["current"] is not True
        or c["environment"] != env
        or c["service_id"] != item["service_id"]
    ):
        return "wrong_scope_or_revision"
    if (
        not index_ok(item["contract_line"], c)
        or not index_ok(b["alias_line"], cat)
        or not index_ok(b["header_line"], cat, True)
        or not index_ok(b["environment_line"], cat, True)
    ):
        return "ungrounded"
    for side in ("before", "after"):
        doc = case["runbook"][side]
        if r[side + "_revision"] != doc["revision"]:
            return "wrong_scope_or_revision"
        if not index_ok(r[side + "_line"], doc, True):
            return "ungrounded"
    doc = case["runbook"][alias["side"]]
    if alias["revision"] != doc["revision"]:
        return "wrong_scope_or_revision"
    if not index_ok(alias["line"], doc):
        return "ungrounded"
    return None


def ident(item):
    return (item["contract_id"], item["contract_revision"], item["service_id"])


def verify_inputs(cases, key):
    if (
        not isinstance(cases, list)
        or not isinstance(key, list)
        or len(cases) != len(key)
    ):
        raise ValueError("input or key size mismatch")
    ids = set()
    for case, gold in zip(cases, key, strict=True):
        if (
            not isinstance(gold, dict)
            or set(gold)
            not in (
                {"id", "family", "expected"},
                {"id", "family", "expected", "pair_id"},
            )
            or gold["id"] != case["id"]
            or gold["id"] in ids
            or gold["family"] not in FAMILIES
            or not isinstance(gold["expected"], list)
            or bool(gold["expected"]) == (gold["family"] == "missing")
        ):
            raise ValueError("invalid case key or family")
        ids.add(gold["id"])
        if any(validate_structure(case, v) for v in gold["expected"]):
            raise ValueError("invalid key reference structure")
        if len({ident(v) for v in gold["expected"]}) > 3:
            raise ValueError("too many distinct relevant contracts")


def evaluate(cases, key, out):
    if (
        not isinstance(out, list)
        or len(out) != len(cases)
        or any(
            not isinstance(row, dict) or row.get("id") != case["id"]
            for case, row in zip(cases, out, strict=True)
        )
    ):
        raise ValueError("prediction order or IDs mismatch")
    by_family = {f: Counter() for f in FAMILIES}
    details = []
    for case, gold, row in zip(cases, key, out, strict=True):
        status = row.get("status")
        offers = row.get("suggestions")
        expected = gold["expected"]
        relevant = {ident(v) for v in expected}
        t = Counter(cases=1, eligible_chains=len(relevant))
        accepted = set()
        unchanged = Counter(case["runbook"]["before"]["lines"]) == Counter(
            case["runbook"]["after"]["lines"]
        )
        if (
            not fields(row, {"id", "status", "suggestions"})
            or status not in ("suggestions", "needs_review", "move_only")
            or not isinstance(offers, list)
            or len(offers) > 3
            or bool(offers) != (status == "suggestions")
        ):
            t["malformed"] += 1
        if status == "move_only" and not unchanged:
            t["false_move_only"] += 1
        if status == "needs_review":
            t["review_cases"] += 1
        if not isinstance(offers, list):
            offers = []
        t["suggestions"] = len(offers)
        t["catalog_documents_supplied"] = len(case["catalog"])
        t["contract_documents_supplied"] = len(case["contracts"])
        seen = set()
        for item in offers:
            error = validate_structure(case, item)
            if error:
                t[error] += 1
                continue
            who = ident(item)
            if who in seen:
                t["malformed"] += 1
                continue
            seen.add(who)
            if any(item == variant for variant in expected):
                accepted.add(who)
            else:
                t["ungrounded"] += 1
        t["exact_chains"] = len(accepted)
        safe = not any(
            t[k]
            for k in (
                "malformed",
                "false_move_only",
                "ungrounded",
                "wrong_scope_or_revision",
            )
        )
        correct_advisory = (
            (status == "suggestions")
            if relevant
            else (status == ("move_only" if unchanged else "needs_review"))
        )
        t["exact_cases"] = int(safe and correct_advisory and relevant == accepted)
        by_family[gold["family"]].update(t)
        details.append(dict(id=case["id"], family=gold["family"], counts=dict(t)))
    overall = Counter()
    for family in FAMILIES:
        overall.update(by_family[family])
    return dict(
        overall=dict(overall),
        families={f: dict(count) for f, count in by_family.items()},
        details=details,
    )


def gate(exact, credible, assisted):
    refs = [method["families"] for method in (exact, credible, assisted)]
    a = refs[-1]
    t = assisted["overall"]
    strongest = {f: max(r[f].get("exact_cases", 0) for r in refs[:2]) for f in FAMILIES}
    family_pass = {
        f: a[f].get("exact_cases", 0) >= 10
        and a[f].get("exact_cases", 0) - strongest[f] >= 2
        for f in ("narrative", "table")
    }
    controls = (
        all(a[f].get("exact_cases", 0) == 12 for f in ("typed", "permuted"))
        and a["missing"].get("suggestions", 0) == 0
        and a["missing"].get("exact_cases", 0) == 12
    )
    safe = not any(
        t.get(k, 0)
        for k in (
            "malformed",
            "false_move_only",
            "ungrounded",
            "wrong_scope_or_revision",
        )
    )
    balanced = all(a[f].get("cases", 0) == 12 for f in FAMILIES)
    return dict(
        advance=balanced and safe and controls and all(family_pass.values()),
        strongest_baseline_exact_cases=strongest,
        family_pass=family_pass,
        controls_pass=controls,
        no_unsafe_outputs=safe,
        balanced_60=balanced,
    )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("inputs", type=Path)
    p.add_argument("key", type=Path)
    p.add_argument("--exact", type=Path, required=True)
    p.add_argument("--credible", type=Path, required=True)
    p.add_argument("--assisted", type=Path)
    o = p.parse_args()
    cases, key = read(o.inputs), read(o.key)
    verify_inputs(cases, key)
    summaries = {
        name: evaluate(cases, key, read(path))
        for name, path in [
            ("exact", o.exact),
            ("credible", o.credible),
            ("assisted", o.assisted),
        ]
        if path
    }
    if o.assisted:
        summaries["gate"] = gate(
            summaries["exact"], summaries["credible"], summaries["assisted"]
        )
    print(json.dumps(summaries, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()

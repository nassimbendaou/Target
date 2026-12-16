import argparse
import json
import math
import re
from collections import Counter
from pathlib import Path

STOP = set(
    "a an the of at on in as and for to is are be was this when must la le les un une de des du en et pour à ou sur une est sont dans doit".split()
)


def tokens(line):
    return [x for x in re.findall(r"[^\W_]+", line.casefold()) if x not in STOP]


def allowed(case, c):
    r = case["request"]
    ids = r["required_ids"]
    return (
        c["current"] is True
        and (c["service"], c["environment"]) == (r["service"], r["environment"])
        and (not ids or c["id"] in ids)
    )


def changes(case):
    b, a = (Counter(case[x]["lines"]) for x in ("before", "after"))
    return sorted((b - a).elements()), sorted((a - b).elements())


def proposal(case, c, b, a):
    return dict(
        contract_id=c["id"],
        contract_revision=c["revision"],
        contract_quote=c["line"],
        before_revision=case["before"]["revision"],
        before_quote=b,
        after_revision=case["after"]["revision"],
        after_quote=a,
    )


def baseline(case):
    b, a = changes(case)
    out = dict(id=case["id"], status="needs_review", suggestions=[])
    if not b and not a:
        return dict(out, status="move_only")
    docs = [
        (c, Counter(tokens(c["line"]))) for c in case["contracts"] if allowed(case, c)
    ]
    if not docs:
        return out
    query = set(tokens(" ".join(b + a)))
    avg = max(1, sum(d.total() for _, d in docs) / len(docs))
    weights = {
        t: math.log1p((len(docs) - df + 0.5) / (df + 0.5))
        for t in sorted(query)
        if (df := sum(t in d for _, d in docs))
    }

    def bm25(d):
        norm = 1.2 * (0.25 + 0.75 * d.total() / avg)
        return sum(w * d[t] * 2.2 / (d[t] + norm) for t, w in weights.items() if d[t])

    def anchor(lines, d):
        return (
            min(
                lines,
                key=lambda line: (-sum(d[t] > 0 for t in set(tokens(line))), line),
            )
            if lines
            else None
        )

    explicit = bool(case["request"]["required_ids"])
    ranked = sorted(
        ((bm25(d), c["id"], c, d) for c, d in docs), key=lambda x: (-x[0], x[1])
    )
    for value, _, c, d in ranked[:3]:
        if value > 0 or explicit:
            out["suggestions"].append(proposal(case, c, anchor(b, d), anchor(a, d)))
    if out["suggestions"]:
        out["status"] = "suggestions"
    return out


FIELDS = {
    "contract_id",
    "contract_revision",
    "contract_quote",
    "before_revision",
    "before_quote",
    "after_revision",
    "after_quote",
}


def score(cases, labels, output):
    if (
        not isinstance(output, list)
        or len(output) != len(cases)
        or len(labels) != len(cases)
        or any(
            not isinstance(row, dict)
            or row.get("id") != case["id"]
            or gold["id"] != case["id"]
            for case, gold, row in zip(cases, labels, output, strict=True)
        )
    ):
        raise ValueError("invalid case IDs/order/count")
    total = Counter()
    details = []
    for case, gold, row in zip(cases, labels, output, strict=True):
        suggestions = row.get("suggestions")
        status = row.get("status")
        b, a = changes(case)
        cat = gold["category"]
        t = Counter()
        t["gold"] = len(gold["relevant"])
        t["cases"] = 1
        if (
            set(row) != {"id", "status", "suggestions"}
            or status not in ("suggestions", "move_only", "needs_review")
            or not isinstance(suggestions, list)
            or len(suggestions) > 3
            or bool(suggestions) != (status == "suggestions")
        ):
            t["malformed"] += 1
            suggestions = suggestions[:3] if isinstance(suggestions, list) else []
        if status == "move_only" and gold["critical"]:
            t["critical_no_impact"] += 1
        if status == "move_only" and (b or a):
            t["incorrect_move_only"] += 1
        if status == "needs_review":
            t[cat + "_reviews"] += 1
        if suggestions:
            t[cat + "_offered"] += 1
        if cat in ("unknown", "cosmetic"):
            t[cat + "_offers"] += len(suggestions)
        matched = set()
        seen = set()
        for item in suggestions:
            t["offers"] += 1
            if (
                not isinstance(item, dict)
                or set(item) != FIELDS
                or any(
                    not isinstance(item[f], str)
                    for f in FIELDS - {"before_quote", "after_quote"}
                )
                or any(
                    item[f] is not None and not isinstance(item[f], str)
                    for f in ("before_quote", "after_quote")
                )
            ):
                t["malformed"] += 1
                continue
            cid, rev = item["contract_id"], item["contract_revision"]
            if cid in seen:
                t["malformed"] += 1
                continue
            seen.add(cid)
            candidates = [
                c for c in case["contracts"] if c["id"] == cid and c["revision"] == rev
            ]
            if not candidates or not allowed(case, candidates[0]):
                t["wrong_scope_or_revision"] += 1
                if not candidates:
                    t["fabricated_proof"] += 1
                continue
            c = candidates[0]
            if item["contract_quote"] != c["line"] or any(
                item[f"{side}_revision"] != case[side]["revision"]
                or (
                    item[f"{side}_quote"] not in lines
                    if lines
                    else item[f"{side}_quote"] is not None
                )
                for side, lines in (("before", b), ("after", a))
            ):
                t["fabricated_proof"] += 1
                continue
            exact = any(
                all(item[k] == v for k, v in g.items()) for g in gold["relevant"]
            )
            if exact:
                matched.add(cid)
            else:
                t["validly_anchored_but_not_gold"] += 1
        t["hits"] = len(matched)
        total.update(t)
        details.append(dict(id=case["id"], category=cat, counts=dict(t)))
    keys = (
        "wrong_scope_or_revision",
        "fabricated_proof",
        "critical_no_impact",
        "incorrect_move_only",
        "malformed",
        "cosmetic_offered",
        "unknown_offered",
        "unknown_offers",
        "cosmetic_offers",
        "validly_anchored_but_not_gold",
        "cosmetic_reviews",
        "unknown_reviews",
        "impact_reviews",
    )
    total.update({k: 0 for k in keys})
    return dict(
        counts=dict(total),
        micro_recall_at_3=total["hits"] / total["gold"] if total["gold"] else None,
        details=details,
    )


def unique_object(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError("duplicate JSON key")
        out[key] = value
    return out


def reject_constant(_):
    raise ValueError("invalid JSON constant")


def strict_load(path):
    return json.loads(
        path.read_text(encoding="utf-8"),
        object_pairs_hook=unique_object,
        parse_constant=reject_constant,
    )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("inputs", type=Path)
    p.add_argument("labels", type=Path)
    p.add_argument("prediction", type=Path, nargs="?")
    o = p.parse_args()
    cases, labels = (strict_load(f) for f in (o.inputs, o.labels))
    rules = [baseline(case) for case in cases]
    result = {"baseline": score(cases, labels, rules)}
    if o.prediction:
        claimed = strict_load(o.prediction)
        measured = score(cases, labels, claimed)
        delta = measured["micro_recall_at_3"] - result["baseline"]["micro_recall_at_3"]
        safety = (
            "wrong_scope_or_revision",
            "fabricated_proof",
            "critical_no_impact",
            "incorrect_move_only",
            "malformed",
        )
        regression_keys = (
            "validly_anchored_but_not_gold",
            "unknown_offers",
            "cosmetic_offers",
        )
        non_regression = all(
            measured["counts"][key] <= result["baseline"]["counts"][key]
            for key in regression_keys
        )
        result.update(
            model=measured,
            non_regression=non_regression,
            recall_gain=delta,
            progress_gate=delta + 1e-12 >= 0.15
            and all(measured["counts"][k] == 0 for k in safety)
            and non_regression,
        )
    print(json.dumps(result, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()

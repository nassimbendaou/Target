"""Structural feasibility only. Does not call rank, fitted/pinned models or trainers."""

import argparse
import importlib
import json
from pathlib import Path

from experiments.evidence_rerank.benchmark import eligible_sources, lexical_pool


def unique(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError(f"duplicate JSON key {key}")
        out[key] = value
    return out


def load(path):
    def nonfinite(raw):
        raise ValueError(f"invalid JSON number {raw}")

    return json.loads(
        Path(path).read_text(encoding="utf-8"),
        object_pairs_hook=unique,
        parse_constant=nonfinite,
    )


def index(rows, name):
    if not isinstance(rows, list):
        raise ValueError(f"{name}: expected array")
    out = {}
    for row in rows:
        ident = row["id"]
        if not isinstance(ident, str) or not ident or ident in out:
            raise ValueError(f"{name}: invalid or duplicate ID")
        out[ident] = row
    return out


def require(condition, explanation):
    if not condition:
        raise ValueError(explanation)


def preflight(exp, cases, key, calibration):
    cases, key = index(cases, "cases"), index(key, "key")
    require(set(cases) == set(key) and len(cases) == 36, "ID mismatch or size != 36")
    cut = calibration["threshold"]
    require(type(cut) is int and cut == 1, "wrong frozen cutoff")
    digest = exp.source_digest()
    require(digest == calibration["source_sha256"], "frozen source digest mismatch")
    rows, neg, positives, twin_rows = {}, [], [], []
    for ident, case in sorted(cases.items()):
        gold, twin = key[ident]["expected_ref"], key[ident]["twin_id"]
        common, logic, texts = exp.matrix(case)
        pool = tuple(common)
        reference = tuple(x["ref"] for x in lexical_pool(case, eligible_sources(case)))
        require(
            pool == reference and len(set(pool)) == len(pool), f"nonstock pool: {ident}"
        )
        require(set(logic) == set(texts) == set(pool), f"feature/ref mismatch: {ident}")
        signal = exp.gate_signal(logic)
        allowed = signal >= cut
        fixed = {ref: exp.stock.fixed(common[ref]) for ref in pool}
        if gold is None:
            require(twin is None and len(pool) == 2, f"invalid negative: {ident}")
            neg.append(ident)
        else:
            require(
                isinstance(gold, str)
                and gold
                and isinstance(twin, str)
                and twin != ident
                and twin in key,
                f"invalid positive: {ident}",
            )
            require(
                gold in {x["ref"] for x in eligible_sources(case)},
                f"gold outside exact scope: {ident}",
            )
            positives.append(ident)
        rows[ident] = {
            "pool": pool,
            "gate_signal": signal,
            "gate_allowed": allowed,
            "gold_in_pool": gold in pool,
            "potentially_correct": allowed and gold in pool,
            "fixed_offer": min(pool, key=lambda ref: (-fixed[ref], pool.index(ref)))
            if allowed and pool
            else None,
        }
    require(
        len(positives) == 24 and len(neg) == 12, "wrong positive and negative quotas"
    )
    for ident in positives:
        gold, twin = key[ident]["expected_ref"], key[ident]["twin_id"]
        require(
            key[twin]["twin_id"] == ident
            and key[twin]["expected_ref"] not in (None, gold),
            f"nonreciprocal pair or duplicate pair gold: {ident}",
        )
        require(
            rows[ident]["pool"] == rows[twin]["pool"],
            f"unstable ordered twin pool: {ident}",
        )
        if ident < twin:
            twin_rows.append(
                {
                    "ids": [ident, twin],
                    "potential_whole_pair": all(
                        rows[i]["potentially_correct"] for i in (ident, twin)
                    ),
                    "fixed_whole_pair": all(
                        rows[i]["fixed_offer"] == key[i]["expected_ref"]
                        for i in (ident, twin)
                    ),
                }
            )
    require(len(twin_rows) == 12, "wrong pair count")
    pairs_cap = sum(row["potential_whole_pair"] for row in twin_rows)
    fixed_pairs = sum(row["fixed_whole_pair"] for row in twin_rows)
    positive_cap = sum(rows[i]["potentially_correct"] for i in positives)
    bad_neg = [i for i in neg if rows[i]["gate_allowed"]]
    blockers = [
        label
        for label, blocked in (
            ("below_10_pairs", pairs_cap < 10),
            ("below_22_positives", positive_cap < 22),
            ("fixed_competitor_margin_impossible", pairs_cap < fixed_pairs + 3),
            ("negative_mandatory_offers", bool(bad_neg)),
        )
        if blocked
    ]
    return {
        "status": "stop_before_fitted_inference"
        if blockers
        else "preflight_not_ruled_out",
        "blockers": blockers,
        "cut": cut,
        "source_sha256": digest,
        "positive_gate_allowed": sum(rows[i]["gate_allowed"] for i in positives),
        "positive_upper_bound": positive_cap,
        "whole_pair_upper_bound": pairs_cap,
        "fixed_whole_pairs": fixed_pairs,
        "mandatory_negative_offer_ids": bad_neg,
        "pairs": twin_rows,
        "rows": {
            i: {k: v for k, v in row.items() if k != "fixed_offer"}
            for i, row in rows.items()
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("experiment_module")
    for name in ("cases", "key", "calibration"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    digest = preflight(
        importlib.import_module(args.experiment_module),
        load(args.cases),
        load(args.key),
        load(args.calibration),
    )
    print(json.dumps(digest, sort_keys=True, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()

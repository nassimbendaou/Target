"""Independent, offline top-1 scorer; run from repo root with PYTHONPATH=."""

import argparse
from collections import Counter
import json
from pathlib import Path

from experiments.evidence_rerank.benchmark import (
    REF,
    bounded_text,
    eligible_sources,
    lexical_pool,
    partition,
)

FAMILIES = {"paraphrase": 24, "exact": 12, "absent": 12}
REQUIRED = {"bm25", "heuristic", "untrained", "trained"}
INCUMBENTS = {"mmarco", "blend"}
FIELDS = ("input_sources", "exact_scope_candidates", "offering_candidates")


def unique_object(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError(f"duplicate JSON member: {key}")
        result[key] = value
    return result


def read(path):
    def invalid_constant(value):
        raise ValueError(f"non-JSON number: {value}")

    return json.loads(
        Path(path).read_text(encoding="utf-8"),
        object_pairs_hook=unique_object,
        parse_constant=invalid_constant,
    )


def index(rows, name):
    if not isinstance(rows, list):
        raise ValueError(f"{name} must be an array")
    result = {}
    for row in rows:
        ident = row.get("id") if isinstance(row, dict) else None
        if not isinstance(ident, str) or not ident or ident in result:
            raise ValueError(f"invalid or duplicate ID in {name}")
        result[ident] = row
    return result


def score(cases, key, output):
    cases = index(cases, "cases")
    key = index(key, "key")
    if (
        set(cases) != set(key)
        or Counter(x.get("family") for x in key.values()) != FAMILIES
    ):
        raise ValueError("case/key IDs or frozen family quotas differ")
    predictions = output["predictions"]
    audit = output["audit"]
    declared = set(predictions)
    if not REQUIRED <= declared <= REQUIRED | INCUMBENTS or set(audit) != set(cases):
        raise ValueError("unsupported ranker or audit IDs")
    predictions = {model: index(rows, model) for model, rows in predictions.items()}
    if any(set(rows) != set(cases) for rows in predictions.values()):
        raise ValueError("prediction IDs differ")
    if {case.get("language") for case in cases.values()} != {"en", "fr"}:
        raise ValueError("expected English and French cases")
    masks = {
        k: set() for k in ("all", "en", "fr", *FAMILIES, "no_admissible", "admitted")
    }
    reports = {
        m: {
            "hits": set(),
            "absent_offers": set(),
            "wrong_gold": set(),
            "wrong_scope": set(),
            "outside_pool": set(),
        }
        for m in sorted(declared)
    }
    for ident, case in sorted(cases.items()):
        sources = case["sources"]
        query = case["query"]
        if (
            not isinstance(sources, list)
            or not partition(query)
            or not bounded_text(query.get("text"))
        ):
            raise ValueError(f"invalid cases input: {ident}")
        all_refs = set()
        for source in sources:
            ref = source["ref"]
            if not isinstance(ref, str) or not REF.fullmatch(ref) or ref in all_refs:
                raise ValueError(f"invalid or duplicate source ref: {ident}")
            if not partition(source) or not bounded_text(source.get("text")):
                raise ValueError(f"invalid source metadata: {ident}")
            all_refs.add(ref)
        exact = eligible_sources(case)
        eligible = {x["ref"] for x in exact}
        pool = [x["ref"] for x in lexical_pool(case, exact)]
        counts = (len(sources), len(exact), len(pool))
        received = audit[ident]
        if set(received) != set(FIELDS) or any(
            type(received[k]) is not int or received[k] != n
            for k, n in zip(FIELDS, counts, strict=True)
        ):
            raise ValueError(f"common-pool audit mismatch: {ident}")
        family = key[ident]["family"]
        refs = key[ident]["expected_refs"]
        if (
            not isinstance(refs, list)
            or any(not isinstance(ref, str) for ref in refs)
            or len(set(refs)) != len(refs)
            or not set(refs) <= eligible
            or bool(refs) == (family == "absent")
        ):
            raise ValueError(f"invalid gold refs: {ident}")
        for label in ("all", case["language"], family):
            masks[label].add(ident)
        if family == "absent":
            masks["admitted" if eligible else "no_admissible"].add(ident)
        for model, rows in predictions.items():
            row = rows[ident]
            if set(row) != {"id", "offered_ref"}:
                raise ValueError(f"invalid prediction row: {model}/{ident}")
            offer = row["offered_ref"]
            if offer is None:
                if model == "bm25" and pool:
                    raise ValueError(f"BM25 is not the stock lexical top1: {ident}")
                continue
            if not isinstance(offer, str) or not offer:
                raise ValueError(f"invalid offered ref: {model}/{ident}")
            if model == "bm25" and (not pool or offer != pool[0]):
                raise ValueError(f"BM25 is not the stock lexical top1: {ident}")
            vals = reports[model]
            if offer not in eligible:
                vals["wrong_scope"].add(ident)
            if offer not in pool:
                vals["outside_pool"].add(ident)
            if offer in refs and offer in pool:
                vals["hits"].add(ident)
            elif family == "absent":
                vals["absent_offers"].add(ident)
            else:
                vals["wrong_gold"].add(ident)

    if len(masks["no_admissible"]) != 6 or len(masks["admitted"]) != 6:
        raise ValueError("negative controls must split 6 no admissible / 6 admitted")

    def total(model):
        return len(reports[model]["hits"])

    def strongest(models):
        choices = sorted(models)
        return [model for model in choices if total(model) == max(map(total, choices))]

    deterministic = strongest({"bm25", "heuristic"})
    incumbent = strongest(declared & INCUMBENTS)
    baselines = {"bm25", "heuristic"} | (declared & INCUMBENTS)
    strongest_all = strongest(baselines)

    candidate = reports["trained"]
    refs = deterministic + incumbent
    new_unsupported = {
        model: {
            lane: sorted(candidate[lane] - reports[model][lane])
            for lane in ("absent_offers", "wrong_gold")
        }
        for model in refs
    }
    new_negatives = {
        model: {
            lane: sorted(
                (candidate["absent_offers"] - reports[model]["absent_offers"])
                & masks[lane]
            )
            for lane in ("no_admissible", "admitted")
        }
        for model in refs
    }
    details = {}
    for model, vals in reports.items():
        details[model] = {
            "by_slice": {
                name: {
                    "n": len(ids),
                    "top1": len(vals["hits"] & ids),
                    "absent_offers": len(vals["absent_offers"] & ids),
                    "wrong_gold": len(vals["wrong_gold"] & ids),
                }
                for name, ids in masks.items()
            },
            "refs_by_case": {
                ident: row["offered_ref"] for ident, row in predictions[model].items()
            },
            **{name + "_ids": sorted(values) for name, values in vals.items()},
        }
    valid_protocol = not any(
        v["wrong_scope"] or v["outside_pool"] for v in reports.values()
    )
    gates = {
        "valid_common_pool_protocol": valid_protocol,
        "zero_candidate_wrong_scope": not candidate["wrong_scope"],
        "beats_strongest_baseline_by_three": total("trained")
        >= total(strongest_all[0]) + 3,
        "beats_untrained": total("trained") > total("untrained"),
        "language_and_exact_no_regression": all(
            len(candidate["hits"] & masks[lane])
            >= max(len(reports[m]["hits"] & masks[lane]) for m in baselines)
            for lane in ("en", "fr", "exact")
        ),
        "no_new_unsupported": not any(
            ids for x in new_unsupported.values() for ids in x.values()
        ),
        "no_new_negative_regression": not any(
            ids for x in new_negatives.values() for ids in x.values()
        ),
        "incumbent_measured": bool(incumbent),
    }
    return {
        "gate_pass": all(gates.values()),
        "gate_checks": gates,
        "absolute_unsupported_runtime_blocker": bool(
            candidate["absent_offers"] or candidate["wrong_gold"] or not valid_protocol
        ),
        "runtime_authorized_by_this_score": False,
        "strongest": {
            "deterministic": deterministic,
            "incumbent": incumbent,
            "overall": strongest_all,
        },
        "new_unsupported_by_reference": new_unsupported,
        "new_negative_regressions_by_reference": new_negatives,
        "models": details,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("cases", "key", "predictions"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    report = score(*(read(path) for path in (args.cases, args.key, args.predictions)))
    print(json.dumps(report, sort_keys=True, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()

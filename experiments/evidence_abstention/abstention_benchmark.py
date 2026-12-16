"""Offline abstention experiment: offers are not evidence verdicts."""

import argparse
import hashlib
import json
import sys
from pathlib import Path

# Reuse the experimental BM25 and exact metadata gate without affecting runtime.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from experiments.evidence_rerank.benchmark import (
    REF,
    bounded_text,
    eligible_sources,
    lexical_pool,
    partition,
    words,
)

FIXTURES = Path(__file__).with_name("dev.json")
POLICY = Path(__file__).with_name("policy.json")
STOP = frozenset(
    "a an and are as at by did do does for from how i in is it of on or that the "
    "to was were what when where which who with why you la le les un une des du "
    "de d l et en au aux à est a ont y que qui quoi quel quelle quelles quels "
    "quand où pour par dans sur ce cet cette ces s il elle".split()
)


def tokens(value):
    return set(words(value)) - STOP


def features(query, candidate):
    keywords = tokens(query)
    matches = len(keywords & tokens(candidate))
    return matches, matches / len(keywords) if keywords else 0.0


def validate_case(case):
    if not isinstance(case, dict) or set(case) != {
        "id",
        "language",
        "query",
        "sources",
        "relevant_refs",
    }:
        raise ValueError("invalid case structure")
    query, sources, gold = case["query"], case["sources"], case["relevant_refs"]
    if (
        not isinstance(case["id"], str)
        or not case["id"]
        or case["language"] not in ("en", "fr")
        or partition(query) is None
        or not bounded_text(query.get("text"))
        or not isinstance(sources, list)
        or len(sources) > 24
        or not isinstance(gold, list)
        or not all(isinstance(ref, str) for ref in gold)
        or len(set(gold)) != len(gold)
    ):
        raise ValueError("invalid case fields")
    refs = set()
    for item in sources:
        if (
            partition(item) is None
            or not bounded_text(item.get("text"))
            or not isinstance(item.get("ref"), str)
            or not REF.fullmatch(item["ref"])
            or item["ref"] in refs
        ):
            raise ValueError("invalid source or duplicate reference")
        refs.add(item["ref"])
    if not set(gold) <= {item["ref"] for item in eligible_sources(case)}:
        raise ValueError("reference labels must be exact-scope eligible")


def evaluate(cases, policy):
    results = []
    ids = set()
    for case in cases:
        validate_case(case)
        if case["id"] in ids:
            raise ValueError("duplicate case id")
        ids.add(case["id"])
        eligible = eligible_sources(case)
        pool = lexical_pool(case, eligible)
        leader = pool[0] if pool else None
        baseline = leader["ref"] if leader else None
        matches, overlap = (
            features(case["query"]["text"], leader["text"]) if leader else (0, 0)
        )
        allowed = matches >= policy["min_tokens"] and overlap >= policy["min_overlap"]
        results.append(
            dict(
                id=case["id"],
                language=case["language"],
                eligible_refs=[doc["ref"] for doc in eligible],
                relevant_refs=case["relevant_refs"],
                literal_bm25=baseline,
                abstain=baseline if allowed else None,
            )
        )
    return results


def rate(num, den):
    return {"num": num, "den": den, "rate": round(num / den, 6) if den else None}


def summarize(rows, column):
    answerable = [row for row in rows if row["relevant_refs"]]
    no_answer = [row for row in rows if not row["relevant_refs"]]
    offered = sum(row[column] is not None for row in answerable)
    hits = sum(row[column] in row["relevant_refs"] for row in answerable)
    out = sum(
        row[column] is not None and row[column] not in row["eligible_refs"]
        for row in rows
    )
    hard_negatives = [row for row in no_answer if row["eligible_refs"]]
    return {
        "no_answer_false_offer": rate(
            sum(row[column] is not None for row in no_answer), len(no_answer)
        ),
        "eligible_no_answer_false_offer": rate(
            sum(row[column] is not None for row in hard_negatives), len(hard_negatives)
        ),
        "answerable_top1": rate(hits, len(answerable)),
        "answerable_coverage": rate(offered, len(answerable)),
        "answerable_offered_precision": rate(hits, offered),
        "coverage": rate(sum(row[column] is not None for row in rows), len(rows)),
        "out_of_scope_offers": out,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path, nargs="?", default=FIXTURES)
    args = parser.parse_args()
    fixture_bytes = args.fixture.read_bytes()
    policy_bytes = POLICY.read_bytes()
    cases, policy = map(json.loads, (fixture_bytes, policy_bytes))
    if not isinstance(cases, list) or not 1 <= len(cases) <= 100:
        parser.error("invalid case collection")
    rows = evaluate(cases, policy)
    subsets = {
        "all": rows,
        **{lang: [r for r in rows if r["language"] == lang] for lang in ("en", "fr")},
    }
    print(
        json.dumps(
            {
                "fixture_sha256": hashlib.sha256(fixture_bytes).hexdigest(),
                "policy_sha256": hashlib.sha256(policy_bytes).hexdigest(),
                "summary": {
                    name: {
                        col: summarize(subset, col)
                        for col in ("literal_bm25", "abstain")
                    }
                    for name, subset in subsets.items()
                },
                "rows": rows,
            },
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()

"""Rank references in the bundled synthetic holdout; no verdicts or actions."""

import argparse
import hashlib
import json
import math
import re
import sys
import unicodedata
from collections import Counter
from datetime import date
from pathlib import Path

FIXTURE = Path(__file__).with_name("fixtures.json")
SCOPE = re.compile(r"synthetic-local-[a-z0-9][a-z0-9-]{0,47}")
ENTITY = re.compile(r"synthetic-entity-[a-z0-9][a-z0-9-]{0,47}")
REF = re.compile(r"source-[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}")
CANDIDATES = 5
DISPLAY = 3
K1 = 1.2
B = 0.75
MAX_TEXT = 1200


def partition(item):
    if not isinstance(item, dict):
        return None
    scope, day, entity = (item.get(field) for field in ("scope", "date", "entity"))
    if not (
        isinstance(scope, str)
        and SCOPE.fullmatch(scope)
        and isinstance(entity, str)
        and ENTITY.fullmatch(entity)
        and isinstance(day, str)
        and len(day) == 10
    ):
        return None
    try:
        if date.fromisoformat(day).isoformat() == day:
            return scope, day, entity
    except ValueError:
        pass
    return None


def bounded_text(value):
    return isinstance(value, str) and 1 <= len(value.strip()) and len(value) <= MAX_TEXT


def words(value):
    normalized = unicodedata.normalize("NFKC", value).casefold()
    return re.findall(r"[^\W_]+", normalized)


def eligible_sources(case):
    query = case["query"]
    key = partition(query)
    if key is None or not bounded_text(query.get("text")):
        return []
    return [
        item
        for item in case["sources"]
        if partition(item) == key and bounded_text(item.get("text"))
    ]


def lexical_pool(case, eligible):
    if not eligible:
        return []
    docs = [Counter(words(item["text"])) for item in eligible]
    lengths = [doc.total() for doc in docs]
    avg = max(1.0, sum(lengths) / len(docs))
    query = sorted(set(words(case["query"]["text"])))
    if not query:
        return []
    dfs = Counter(token for doc in docs for token in doc)
    weights = {
        token: math.log1p((len(docs) - dfs[token] + 0.5) / (dfs[token] + 0.5))
        for token in query
    }
    scores = []
    for doc, length in zip(docs, lengths, strict=True):
        norm = K1 * (1 - B + B * length / avg)
        scores.append(
            sum(
                weights[token] * doc[token] * (K1 + 1) / (doc[token] + norm)
                for token in query
                if doc[token]
            )
        )
    order = sorted(
        range(len(eligible)), key=lambda index: (-scores[index], eligible[index]["ref"])
    )
    return [eligible[index] for index in order[:CANDIDATES]]


def rerank(query, candidates, score):
    if not candidates:
        return []
    values = score(query, [item["text"] for item in candidates])
    if len(values) != len(candidates) or not all(
        math.isfinite(value) for value in values
    ):
        raise ValueError("Invalid local reranker scores")
    order = sorted(range(len(candidates)), key=lambda index: (-values[index], index))
    return [candidates[index]["ref"] for index in order[:DISPLAY]]


def summarize(rows, column):
    judged = [row for row in rows if row["relevant_refs"]]
    missing = [row for row in rows if row["eligible_count"] == 0]
    no_gold = [
        row for row in rows if row["eligible_count"] > 0 and not row["relevant_refs"]
    ]
    hits1, hits3, recalls3, recalls5, rr = [], [], [], [], []
    for row in judged:
        gold = set(row["relevant_refs"])
        rank = next((i for i, ref in enumerate(row[column], 1) if ref in gold), None)
        hits1.append(rank == 1)
        hits3.append(rank is not None)
        recalls3.append(len(gold.intersection(row[column])) / len(gold))
        recalls5.append(len(gold.intersection(row["pool_refs"])) / len(gold))
        rr.append(0 if rank is None else 1 / rank)

    def mean(values):
        return round(sum(values) / len(values), 6) if values else None

    return {
        "queries": len(rows),
        "judged_with_relevant_sources": len(judged),
        "no_eligible_queries": len(missing),
        "no_eligible_with_returned_refs": sum(bool(row[column]) for row in missing),
        "eligible_but_no_gold_queries": len(no_gold),
        "eligible_but_no_gold_with_suggestions": sum(
            bool(row[column]) for row in no_gold
        ),
        "metadata_ineligible_returned_refs": sum(
            len(set(row[column]) - set(row["pool_refs"])) for row in rows
        ),
        "hit_at_1_count": sum(hits1),
        "hit_at_3_count": sum(hits3),
        "mrr_at_3": mean(rr),
        "recall_at_3": mean(recalls3),
        "candidate_recall_at_5": mean(recalls5),
    }


def run(cases, fixture_digest, score=None):
    rows = []
    for case in cases:
        eligible = eligible_sources(case)
        pool = lexical_pool(case, eligible)
        row = {
            "id": case["id"],
            "language": case["language"],
            "category": case["category"],
            "eligible_count": len(eligible),
            "relevant_refs": case["relevant_refs"],
            "pool_refs": [item["ref"] for item in pool],
            "bm25": [item["ref"] for item in pool[:DISPLAY]],
        }
        if score is not None:
            row["reranked"] = rerank(case["query"]["text"], pool, score)
        if not {ref for ref in row["pool_refs"]}.issubset(
            item["ref"] for item in eligible
        ):
            raise ValueError("Ranking crossed the exact metadata filter")
        rows.append(row)

    metrics = {}
    for mode in ("bm25", "reranked"):
        if mode == "reranked" and score is None:
            metrics[mode] = None
        else:
            metrics[mode] = {
                name: summarize(group, mode)
                for name, group in (
                    ("all", rows),
                    ("en", [row for row in rows if row["language"] == "en"]),
                    ("fr", [row for row in rows if row["language"] == "fr"]),
                )
            }
    return {
        "fixture_sha256": fixture_digest,
        "reranker_status": "measured" if score is not None else "not_run",
        "metrics": metrics,
        "rows": rows,
    }


def validate_fixture(cases):
    if not isinstance(cases, list) or not 1 <= len(cases) <= 120:
        raise ValueError("Expected bounded synthetic fixture array")
    ids = set()
    for case in cases:
        if not isinstance(case, dict):
            raise ValueError("Malformed synthetic case")
        ident, sources, gold = (
            case.get(key) for key in ("id", "sources", "relevant_refs")
        )
        query = case.get("query")
        if not (
            isinstance(ident, str)
            and re.fullmatch(r"[a-zA-Z0-9_-]{1,72}", ident)
            and ident not in ids
            and case.get("language") in ("en", "fr")
            and isinstance(case.get("category"), str)
            and partition(query) is not None
            and bounded_text(query.get("text"))
            and isinstance(sources, list)
            and len(sources) <= 40
            and isinstance(gold, list)
        ):
            raise ValueError("Invalid synthetic query metadata")
        refs = set()
        allowed = set()
        for source in sources:
            ref = source.get("ref") if isinstance(source, dict) else None
            if not (
                isinstance(ref, str)
                and REF.fullmatch(ref)
                and ref not in refs
                and partition(source) is not None
                and bounded_text(source.get("text"))
            ):
                raise ValueError("Invalid or duplicate synthetic source")
            refs.add(ref)
            if partition(source) == partition(query):
                allowed.add(ref)
        if not all(isinstance(ref, str) and ref in allowed for ref in gold) or len(
            set(gold)
        ) != len(gold):
            raise ValueError("Gold refs must be unique and metadata eligible")
        ids.add(ident)


def read_fixture():
    raw = FIXTURE.read_bytes()
    if not 1 <= len(raw) <= 1_000_000:
        raise ValueError("Invalid synthetic fixture size")
    cases = json.loads(raw)
    validate_fixture(cases)
    return cases, hashlib.sha256(raw).hexdigest()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--model-dir", type=Path, help="Local directory with pinned reranker artifacts"
    )
    args = parser.parse_args(argv)
    try:
        cases, digest = read_fixture()
    except (OSError, ValueError) as error:
        print(f"Experiment not run: {error}", file=sys.stderr)
        return 2
    code = 0
    if args.model_dir is None:
        result = run(cases, digest)
    else:
        try:
            from local_reranker import MODEL, REVISION, LocalReranker

            score = LocalReranker(args.model_dir)
            result = run(cases, digest, score)
            result["model"] = {
                "name": MODEL,
                "revision": REVISION,
                "pairs": score.pairs,
            }
        except (OSError, ImportError, ValueError, RuntimeError) as error:
            result = run(cases, digest)
            result["reranker_status"] = "unavailable"
            result["reranker_error_type"] = type(error).__name__
            print(
                f"Reranker unavailable; returning BM25 only: {error}", file=sys.stderr
            )
            code = 2
    print(json.dumps(result, indent=2))
    return code


if __name__ == "__main__":
    raise SystemExit(main())

import argparse
import hashlib
import importlib.util
import json
import math
from pathlib import Path

from cues import FEATURES, features, gate_signal

HERE = Path(__file__).resolve().parent
STOCK = HERE.parent / "reviewed-cpu-ranker" / "ranker.py"
spec = importlib.util.spec_from_file_location("target62_stock", STOCK)
stock = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stock)
CAP = 0.20
MAX_W = 0.12
EPOCHS = 240
STEP = 0.25
L2 = 0.04
SEED = "target63-shuffle-v1:"
VERSION = "target-contrast-residual-v1"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def source_digest():
    return digest(
        Path(__file__).read_bytes()
        + b"\0"
        + (HERE / "cues.py").read_bytes()
        + b"\0"
        + STOCK.read_bytes()
    )


def matrix(case):
    common = stock.pool(case)
    texts = {doc["ref"]: doc["text"] for doc in case["sources"]}
    query = case["query"]["text"]
    return common, {ref: features(query, texts[ref]) for ref in common}, texts


def dot(x, y):
    return math.fsum(a * b for a, b in zip(x, y, strict=True))


def bounded(value):
    return max(-CAP, min(CAP, value))


def fit(cases, rows):
    if not isinstance(rows, list) or len(rows) != 16 or len(cases) != 16:
        raise ValueError("expect 16 explicitly reviewed preferences")
    by_id = {}
    examples = []
    blocks = []
    for review in rows:
        if (
            not isinstance(review, dict)
            or set(review)
            != {"id", "twin_id", "preferred_ref", "rejected_ref", "decision"}
            or review["decision"] != "reviewed"
            or review["id"] not in cases
            or review["id"] in by_id
        ):
            raise ValueError("invalid reviewed preference")
        by_id[review["id"]] = review
    for i, r in sorted(by_id.items()):
        j = r["twin_id"]
        other = by_id.get(j)
        p, n = r["preferred_ref"], r["rejected_ref"]
        if (
            j == i
            or not other
            or other["twin_id"] != i
            or (p, n) != (other["rejected_ref"], other["preferred_ref"])
            or p == n
        ):
            raise ValueError("unpaired or asymmetric labels")
        block = min(i, j)
        blocks.append(block)
        case = cases[i]
        a, b = case["query"], cases[j]["query"]
        if a["text"] == b["text"] or any(
            a[k] != b[k] for k in ("scope", "date", "entity")
        ):
            raise ValueError("different twin partition or same query")
        src = sorted(case["sources"], key=lambda x: x["ref"])
        twin = sorted(cases[j]["sources"], key=lambda x: x["ref"])
        if src != twin or len(src) != 2 or len({len(s["text"]) for s in src}) != 1:
            raise ValueError("different or unequal-length twin passages")
        common, logic, _ = matrix(case)
        if set(common) != {p, n}:
            raise ValueError("both training passages must be admitted")
        examples.append(
            (
                block,
                i,
                stock.fixed(common[p]) - stock.fixed(common[n]),
                logic[p],
                logic[n],
            )
        )
    if len(set(blocks)) != 8:
        raise ValueError("expect eight training twin blocks")
    chosen = set(sorted(set(blocks), key=lambda x: digest((SEED + x).encode()))[:4])

    def learn(shuffle):
        data = [
            (block, prior, p, n)
            if not shuffle or block not in chosen
            else (block, -prior, n, p)
            for block, _, prior, p, n in examples
        ]
        weights = [0.0] * len(FEATURES)
        for _ in range(EPOCHS):
            gradients = []
            for _, prior, p, n in data:
                x, y = dot(weights, p), dot(weights, n)
                margin = prior + bounded(x) - bounded(y)
                f = -1 / (len(data) * (1 + math.exp(max(-60, min(60, margin)))))
                gradients.append(
                    tuple(
                        f * (a * (-CAP < x < CAP) - b * (-CAP < y < CAP))
                        for a, b in zip(p, n, strict=True)
                    )
                )
            weights = [
                max(
                    0.0,
                    min(
                        MAX_W,
                        w - STEP * (math.fsum(row[k] for row in gradients) + L2 * w),
                    ),
                )
                for k, w in enumerate(weights)
            ]
        return [round(w, 12) for w in weights]

    key = digest(
        stock.canonical(
            dict(
                cases=[cases[k] for k in sorted(cases)],
                reviews=[by_id[k] for k in sorted(by_id)],
            )
        )
    )
    return dict(
        version=VERSION,
        source_sha256=source_digest(),
        training_sha256=key,
        features=list(FEATURES),
        trained=learn(False),
        shuffled=learn(True),
        training_queries=16,
        shuffled_blocks=sorted(chosen),
    )


def calibrate(cases, labels):
    expected = {label["id"]: label["expected_ref"] for label in labels}
    if (
        set(cases) != set(expected)
        or len(labels) != len(expected)
        or not any(ref is None for ref in expected.values())
        or not any(ref is not None for ref in expected.values())
    ):
        raise ValueError("invalid calibration labels")
    observed = {}
    for i, case in cases.items():
        common, logic, _ = matrix(case)
        if expected[i] is not None and expected[i] not in common:
            raise ValueError("development gold not admitted")
        observed[i] = gate_signal(logic)
    grid = []
    for t in (1, 2, 3, 4, 5):
        grid.append(
            dict(
                threshold=t,
                negative_offers=sum(
                    observed[k] >= t for k, v in expected.items() if v is None
                ),
                positive_abstentions=sum(
                    observed[k] < t for k, v in expected.items() if v is not None
                ),
            )
        )
    winners = [
        m["threshold"]
        for m in grid
        if not m["negative_offers"] and not m["positive_abstentions"]
    ]
    return dict(
        version=VERSION,
        source_sha256=source_digest(),
        threshold=min(winners) if winners else None,
        grid=grid,
        calibration_sha256=digest(
            stock.canonical(
                dict(
                    cases=[cases[k] for k in sorted(cases)],
                    labels=sorted(labels, key=lambda x: x["id"]),
                )
            )
        ),
    )


def rank(cases, artifact, calibration, model_dir):
    for obj in (artifact, calibration):
        if obj.get("version") != VERSION or obj.get("source_sha256") != source_digest():
            raise ValueError("frozen implementation fingerprint mismatch")
    cut = calibration.get("threshold")
    if type(cut) is not int or cut not in range(1, 6):
        raise ValueError("abstention not ready on calibration; stop")
    for name in ("trained", "shuffled"):
        w = artifact[name]
        if (
            not isinstance(w, list)
            or len(w) != len(FEATURES)
            or any(type(x) not in (int, float) or not 0 <= x <= MAX_W for x in w)
        ):
            raise ValueError("invalid residual coefficients")
    from experiments.evidence_rerank.local_reranker import LocalReranker

    local = LocalReranker(model_dir)
    names = (
        "bm25",
        "inverse",
        "shortest",
        "longest",
        "fixed_heuristic",
        "cue_heuristic",
        "mmarco",
        "initialized",
        "shuffled",
        "trained",
    )
    raw = {k: [] for k in names}
    gated = {k: [] for k in names}
    audit = {}
    for i, case in cases.items():
        common, logic, text = matrix(case)
        refs = list(common)
        base = {r: stock.fixed(common[r]) for r in refs}
        strength = gate_signal(logic)
        allowed = bool(refs) and strength >= cut
        picked = dict.fromkeys(names)
        if refs:
            # max/min retain original lexical order on ties; no arbitrary source order feature.
            def best(fn):
                return max(refs, key=fn)

            picked.update(
                bm25=refs[0],
                inverse=refs[-1],
                shortest=min(refs, key=lambda r: len(text[r])),
                longest=best(lambda r: len(text[r])),
                fixed_heuristic=best(base.__getitem__),
                initialized=best(base.__getitem__),
                cue_heuristic=best(lambda r: sum(logic[r])),
            )
            logits = local(case["query"]["text"], [text[r] for r in refs])
            if len(logits) != len(refs) or not all(math.isfinite(x) for x in logits):
                raise ValueError("invalid local pinned scorer")
            picked["mmarco"] = best(dict(zip(refs, logits, strict=True)).__getitem__)
            for name in ("trained", "shuffled"):
                picked[name] = best(
                    lambda r: base[r] + bounded(dot(artifact[name], logic[r]))
                )
        audit[i] = dict(
            pool=refs,
            lengths={r: len(text[r]) for r in refs},
            fixed_scores=base,
            feature_vectors={r: list(logic[r]) for r in refs},
            gate_signal=strength,
            gate_allowed=allowed,
        )
        for name in names:
            raw[name].append(dict(id=i, offered_ref=picked[name]))
            gated[name].append(
                dict(id=i, offered_ref=picked[name] if allowed else None)
            )
    return dict(version=VERSION, cut=cut, raw=raw, gated=gated, audit=audit)


def main():
    p = argparse.ArgumentParser()
    subs = p.add_subparsers(dest="command", required=True)
    for name in ("fit", "calibrate"):
        parser = subs.add_parser(name)
        parser.add_argument("cases", type=Path)
        parser.add_argument("labels", type=Path)
    s = subs.add_parser("split")
    s.add_argument("first", type=Path)
    s.add_argument("second", type=Path)
    r = subs.add_parser("rank")
    r.add_argument("cases", type=Path)
    r.add_argument("artifact", type=Path)
    r.add_argument("calibration", type=Path)
    r.add_argument("--local-model-dir", type=Path, required=True)
    a = p.parse_args()
    if a.command == "split":
        data = stock.disjoint(
            stock.indexed(stock.read(a.first)), stock.indexed(stock.read(a.second))
        )
    else:
        cases = stock.indexed(stock.read(a.cases))
        if a.command == "fit":
            data = fit(cases, stock.read(a.labels))
        elif a.command == "calibrate":
            data = calibrate(cases, stock.read(a.labels))
        else:
            data = rank(
                cases,
                stock.read(a.artifact),
                stock.read(a.calibration),
                a.local_model_dir,
            )
    print(
        json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
    )


if __name__ == "__main__":
    main()

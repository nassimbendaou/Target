import argparse
import hashlib
import json
import math
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from experiments.evidence_rerank.benchmark import (
    REF,
    bounded_text,
    eligible_sources,
    lexical_pool,
    partition,
)

VERSION = "target-reviewed-ranknet-v1"
FEATURES = (
    "bm25",
    "coverage",
    "trigrams",
    "phrase",
    "numbers",
    "conciseness",
    "concepts",
)
COEFS = (0.54, 0.18, 0.04, 0.06, 0.04, 0.04, 0.10)
EPOCHS = 240
RATE = 0.35
L2 = 0.035
STOP = set(
    "a an the of at on in as and for to is are be was this when must la le les un une de des du en et pour ou sur est sont dans doit a que qui quoi quel dis did how what was were why can could ce ces avec est vers plus".split()
)
TERMS = (
    (
        "start",
        "started",
        "starting",
        "began",
        "begun",
        "demarrer",
        "demarree",
        "commence",
        "debute",
    ),
    ("end", "ended", "finished", "complete", "completed", "termine", "acheve", "fini"),
    ("failed", "failure", "error", "erreur", "echec", "echoue"),
    ("rejected", "refused", "denied", "rejete", "refuse", "refus"),
    ("timeout", "timed", "deadline", "delai", "expiration", "expire"),
    ("queue", "queued", "pending", "attente", "file"),
    ("skipped", "ignored", "omitted", "ignore", "saute", "omis"),
    ("approved", "authorized", "validated", "approuve", "autorise", "valide"),
    ("memory", "ram", "memoire"),
    ("storage", "disk", "volume", "stockage", "disque"),
    ("duration", "elapsed", "duree"),
    ("retry", "retried", "relance", "reessai"),
    ("unavailable", "offline", "indisponible", "horsligne"),
    ("success", "succeeded", "successful", "succes", "reussi", "reussite"),
)
CONCEPT = {token: i for i, words_ in enumerate(TERMS) for token in words_}


def normalized(text):
    return "".join(
        ch
        for ch in unicodedata.normalize("NFKD", text.casefold())
        if not unicodedata.combining(ch)
    )


def tokens(text):
    return [w for w in re.findall(r"[^\W_]+", normalized(text)) if w not in STOP]


def trigrams(words_):
    return {w[i : i + 3] for w in words_ for i in range(len(w) - 2)}


def overlap(wanted, found):
    return len(wanted & found) / len(wanted) if wanted else 0.0


def make_features(query, text):
    q = tokens(query)
    d = tokens(text)
    Q, D = set(q), set(d)
    # Numbers are query lexical tokens, not inferred dates or technical truth.
    numeric = {w for w in Q if w.isdecimal()}

    def concepts(seq):
        return {CONCEPT[word] for word in seq if word in CONCEPT}

    return (
        overlap(Q, D),
        overlap(trigrams(q), trigrams(d)),
        overlap(set(zip(q, q[1:])), set(zip(d, d[1:]))),
        overlap(numeric, D),
        min(1.0, max(1, len(q)) / max(1, len(d))),
        overlap(concepts(q), concepts(d)),
    )


def bm25(query, docs):
    words_ = sorted(set(tokens(query)))
    counts = [Counter(tokens(d)) for d in docs]
    if not counts:
        return []
    avg = max(1.0, sum(d.total() for d in counts) / len(counts))
    weights = {}
    for w in words_:
        df = sum(w in d for d in counts)
        if df:
            weights[w] = math.log1p((len(counts) - df + 0.5) / (df + 0.5))
    raw = [
        sum(
            weight * d[w] * 2.2 / (d[w] + 1.2 * (0.25 + 0.75 * d.total() / avg))
            for w, weight in weights.items()
            if w in d
        )
        for d in counts
    ]
    top = max(raw, default=0.0)
    return [v / top if top else 0.0 for v in raw]


def pool(case):
    refs = set()
    q = case["query"]
    candidates = case["sources"]
    if partition(q) is None or not bounded_text(q.get("text")) or len(candidates) > 30:
        raise ValueError("invalid query or candidate list")
    for item in candidates:
        ref = item.get("ref")
        if (
            partition(item) is None
            or not bounded_text(item.get("text"))
            or not isinstance(ref, str)
            or not REF.fullmatch(ref)
            or ref in refs
        ):
            raise ValueError("invalid or duplicate candidate")
        refs.add(ref)
    shortlisted = lexical_pool(case, eligible_sources(case))
    text = q["text"]
    # Recompute common retrieval score on precisely this shortlist for comparison.
    scores = bm25(text, [c["text"] for c in shortlisted])
    data = {}
    for c, s in zip(shortlisted, scores, strict=True):
        data[c["ref"]] = (s, *make_features(text, c["text"]))
    return data


def dot(a, b):
    return math.fsum(x * y for x, y in zip(a, b, strict=True))


def fixed(f):
    return dot(COEFS, f)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canonical(data):
    return json.dumps(
        data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def unique(items):
    out = {}
    for k, v in items:
        if k in out:
            raise ValueError("duplicate JSON key")
        out[k] = v
    return out


def finite_number(value):
    value = float(value)
    if not math.isfinite(value):
        raise ValueError("nonfinite JSON value")
    return value


def read(path):
    return json.loads(
        path.read_text(encoding="utf-8"),
        object_pairs_hook=unique,
        parse_float=finite_number,
        parse_constant=finite_number,
    )


GROUPS = ("domain", "template_family", "source_family")


def indexed(cases):
    if not isinstance(cases, list) or not cases:
        raise ValueError("invalid cases")
    rows = {}
    for c in cases:
        if (
            not isinstance(c, dict)
            or any(type(c.get(k)) is not str or not c[k] for k in ("id", *GROUPS))
            or c.get("language") not in ("en", "fr")
            or c["id"] in rows
        ):
            raise ValueError("invalid case ID, group or language")
        rows[c["id"]] = c
    return rows


def disjoint(train, test):
    if train.keys() & test.keys():
        raise ValueError("train/test case IDs overlap")

    def canon_text(rows):
        return {
            " ".join(normalized(item["text"]).split())
            for row in rows.values()
            for item in (row["query"], *row["sources"])
        }

    if canon_text(train) & canon_text(test):
        raise ValueError("train/test normalized texts overlap")
    for name in (*GROUPS, "entity"):

        def selected(c):
            return c["query"]["entity"] if name == "entity" else c[name]

        if {selected(c) for c in train.values()} & {selected(c) for c in test.values()}:
            raise ValueError("train/test groups overlap: " + name)
    return dict(
        disjoint=True,
        groups=[*GROUPS, "entity"],
        case_ids_disjoint=True,
        normalized_texts_disjoint=True,
    )


def train(cases, feedback):
    if not isinstance(feedback, list):
        raise ValueError("invalid feedback list")
    pools = {i: pool(c) for i, c in cases.items()}
    pairs = set()
    audit = Counter()
    for row in feedback:
        if (
            not isinstance(row, dict)
            or row.get("decision") != "reviewed"
            or set(row) != {"id", "preferred_ref", "rejected_ref", "decision"}
            or any(
                type(row[k]) is not str for k in ("id", "preferred_ref", "rejected_ref")
            )
        ):
            audit["ignored_nonreview_or_shape"] += 1
            continue
        case, prefer, reject = (row[k] for k in ("id", "preferred_ref", "rejected_ref"))
        options = pools.get(case, {})
        if prefer == reject or prefer not in options or reject not in options:
            audit["ignored_unadmitted_or_equal"] += 1
            continue
        pair = (case, prefer, reject)
        if pair in pairs:
            audit["duplicate_reviewed_pairs"] += 1
        pairs.add(pair)
    ordered = sorted(pairs)
    if not ordered:
        raise ValueError("no admitted reviewed pairs")
    edges = defaultdict(set)
    for i, p, r in ordered:
        edges[i, p].add(r)

    def visit(i, node, ancestors, done):
        if node in ancestors:
            raise ValueError("contradictory reviewed ranking cycle")
        if node in done:
            return
        for peer in sorted(edges[i, node]):
            visit(i, peer, ancestors | {node}, done)
        done.add(node)

    for i in sorted({i for i, _, _ in ordered}):
        done = set()
        for ref in sorted(pools[i]):
            visit(i, ref, set(), done)
    hierarchy = defaultdict(set)
    pair_counts = Counter(i for i, _, _ in ordered)
    for i in sorted(pair_counts):
        chain = (*[cases[i][g] for g in GROUPS], i)
        for j, value in enumerate(chain):
            hierarchy[chain[:j]].add(value)
    examples = []
    for i, p, r in ordered:
        chain = (*[cases[i][g] for g in GROUPS], i)
        mass = 1 / (
            math.prod(len(hierarchy[chain[:j]]) for j in range(len(chain)))
            * pair_counts[i]
        )
        a, b = pools[i][p], pools[i][r]
        examples.append(
            (mass, fixed(a) - fixed(b), tuple(x - y for x, y in zip(a, b, strict=True)))
        )
    weights = [0.0] * len(FEATURES)
    for _ in range(EPOCHS):
        factors = [
            -mass / (1 + math.exp(max(-60, min(60, prior + dot(weights, d)))))
            for mass, prior, d in examples
        ]
        grad = [
            math.fsum(f * d[j] for f, (_, _, d) in zip(factors, examples, strict=True))
            + L2 * w
            for j, w in enumerate(weights)
        ]
        weights = [w - RATE * g for w, g in zip(weights, grad, strict=True)]
    rounded = [round(w, 12) for w in weights]
    dataset = sha(
        canonical(dict(pairs=ordered, cases=[cases[i] for i in sorted(pair_counts)]))
    )
    artifact = dict(
        model_version=VERSION,
        trainer_sha256=sha(Path(__file__).read_bytes()),
        dataset_sha256=dataset,
        features=list(FEATURES),
        fixed_weights=list(COEFS),
        epochs=EPOCHS,
        step=RATE,
        l2=L2,
        pairs=len(ordered),
        domains=len(hierarchy[()]),
        weights=rounded,
        weights_sha256=sha(canonical(rounded)),
    )
    return artifact, dict(audit)


def artifact_weights(artifact):
    weights = artifact.get("weights")
    if (
        artifact.get("model_version") != VERSION
        or artifact.get("trainer_sha256") != sha(Path(__file__).read_bytes())
        or artifact.get("features") != list(FEATURES)
        or not isinstance(weights, list)
        or len(weights) != len(FEATURES)
        or any(type(w) not in (int, float) or not math.isfinite(w) for w in weights)
        or artifact.get("weights_sha256") != sha(canonical(weights))
    ):
        raise ValueError("incompatible training artifact")
    return weights


def rank_all(cases, weights, local_model_dir=None):
    engine = None
    if local_model_dir is not None:
        from experiments.evidence_rerank.local_reranker import LocalReranker

        engine = LocalReranker(local_model_dir)
    names = ["bm25", "heuristic", "untrained", "trained"] + (
        ["mmarco", "blend"] if engine is not None else []
    )
    result = {name: [] for name in names}
    audit = {}
    for i, c in cases.items():
        data = pool(c)
        audit[i] = dict(
            offering_candidates=len(data),
            input_sources=len(c["sources"]),
            exact_scope_candidates=len(eligible_sources(c)),
        )
        refs = list(data)
        best = {name: None for name in names}
        if refs:

            def top(fn):
                return min(refs, key=lambda ref: (-fn(ref), ref))

            best.update(
                bm25=refs[0],
                heuristic=top(lambda ref: fixed(data[ref])),
                untrained=top(
                    lambda ref: (
                        fixed(data[ref]) + dot((0.0,) * len(FEATURES), data[ref])
                    )
                ),
                trained=top(lambda ref: fixed(data[ref]) + dot(weights, data[ref])),
            )
            if engine is not None:
                text = {p["ref"]: p["text"] for p in c["sources"]}
                values = engine(c["query"]["text"], [text[ref] for ref in refs])
                if len(values) != len(refs) or not all(
                    math.isfinite(v) for v in values
                ):
                    raise ValueError("invalid local mMARCO scores")
                low, high = min(values), max(values)
                raw = dict(zip(refs, values, strict=True))

                def scale(ref):
                    return (raw[ref] - low) / (high - low) if high > low else 0.5

                best.update(
                    mmarco=max(refs, key=raw.__getitem__),
                    blend=top(lambda ref: 0.5 * fixed(data[ref]) + 0.5 * scale(ref)),
                )
        for name in names:
            result[name].append(dict(id=i, offered_ref=best[name]))
    return dict(predictions=result, audit=audit)


def main():
    parser = argparse.ArgumentParser()
    subs = parser.add_subparsers(dest="command", required=True)
    fit = subs.add_parser("train")
    fit.add_argument("cases", type=Path)
    fit.add_argument("feedback", type=Path)
    rank = subs.add_parser("rank")
    rank.add_argument("cases", type=Path)
    rank.add_argument("artifact", type=Path)
    rank.add_argument("--local-model-dir", type=Path)
    split = subs.add_parser("split")
    split.add_argument("train_cases", type=Path)
    split.add_argument("test_cases", type=Path)
    o = parser.parse_args()
    if o.command == "train":
        data, audit = train(indexed(read(o.cases)), read(o.feedback))
        print(json.dumps(audit, sort_keys=True), file=sys.stderr)
    elif o.command == "rank":
        data = rank_all(
            indexed(read(o.cases)),
            artifact_weights(read(o.artifact)),
            o.local_model_dir,
        )
    else:
        data = disjoint(indexed(read(o.train_cases)), indexed(read(o.test_cases)))
    print(
        json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
    )


if __name__ == "__main__":
    main()

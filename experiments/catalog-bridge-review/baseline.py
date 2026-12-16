import json
import math
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

STOP = set(
    "a an the of at on in as and for to is are be was this when must la le les un une de des du en et pour à ou sur une est sont dans doit".split()
)
SID = r"[A-Za-z0-9](?:[A-Za-z0-9_.-]*[A-Za-z0-9])?"
HEADER = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*$")
ENV = re.compile(r"^(?:environment|environnement)\s*:\s*([a-z][a-z-]*)$", re.I)
BARE_ENV = {x.title(): x for x in ("development", "staging", "production")}
BARE_ENV.update({x: x for x in ("development", "staging", "production")})
SEP = re.compile(r"^:?-{3,}:?$")
NOTE = re.compile(
    r'^(?:[-*]\s+)?(?:alias|l[’\u0027]alias|the alias)\s+["«“](.+?)["»”]\s+(?:maps\s+to\s+(?:(?:the\s+)?service\s+)?|(?:désigne|correspond\s+au|est\s+rattaché\s+au)\s+(?:(?:le\s+)?service\s+)?)[`"]?('
    + SID
    + r')[`"]?(?:\s*[,;]\s*(?:environment|environnement)\s*:\s*([a-z][a-z-]*))?\s*\.?$',
    re.I,
)
FIELD = {
    x: v
    for v, xs in {
        "alias": ["alias", "alias name", "nom alias", "nom de l alias"],
        "service_id": [
            "service id",
            "id service",
            "identifiant service",
            "identifiant du service",
        ],
        "environment": ["environment", "environnement", "env"],
    }.items()
    for x in xs
}


def words(text):
    return tuple(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold()))


def raw_alias_words(text):
    return tuple(re.findall(r"[^\W_]+", text))


def alias_words(text):
    text = unicodedata.normalize("NFKD", text.casefold())
    return words("".join(c for c in text if not unicodedata.combining(c)))


def strip_cell(cell):
    return cell.strip().strip("`").strip()


def cells(line):
    s = line.strip().strip("|")
    return [strip_cell(c) for c in s.split("|")] if "|" in line else []


def catalog_rows(source, typed_only=False):
    if source.get("current") is not True:
        return
    lines = source["lines"]
    stack = []
    table = None
    for n, line in enumerate(lines, 1):
        if head := HEADER.match(line):
            depth = len(head[1])
            stack = [(d, e, j) for d, e, j in stack if d < depth]
            if match := ENV.fullmatch(head[2]):
                stack.append((depth, match[1], n))
            elif head[2] in BARE_ENV:
                stack.append((depth, BARE_ENV[head[2]], n))
            table = None
            continue
        env, env_line = stack[-1][1:] if stack else (None, None)
        parts = cells(line)
        fields = [FIELD.get(" ".join(alias_words(c))) for c in parts]
        if (
            not typed_only
            and len(parts) >= 2
            and fields.count("alias") == fields.count("service_id") == 1
            and fields.count("environment") <= 1
            and n < len(lines)
        ):
            bars = cells(lines[n])
            table = (
                (n, fields)
                if len(bars) == len(fields) and all(SEP.fullmatch(v) for v in bars)
                else None
            )
            continue
        if table and parts and all(SEP.fullmatch(v) for v in parts):
            continue
        header_line = None
        items = {}
        if table and len(parts) == len(table[1]):
            header_line = table[0]
            items = {k: v for k, v in zip(table[1], parts, strict=True) if k}
        else:
            table = None
            typed = {}
            for part in parts:
                m = re.fullmatch(r"(alias|service_id|environment)\s*=\s*(.+)", part)
                if m is None or m[1] in typed:
                    typed = {}
                    break
                typed[m[1]] = strip_cell(m[2])
            if {"alias", "service_id"} <= typed.keys():
                items = typed
            elif not typed_only and (m := NOTE.fullmatch(line.strip())):
                items = {"alias": m[1], "service_id": m[2]}
                if m[3] is not None:
                    items["environment"] = m[3]
        if "environment" in items:
            if env is not None and env != items["environment"]:
                continue
            env, env_line = items["environment"], None
        tokenize_alias = raw_alias_words if typed_only else alias_words
        alias = tokenize_alias(items.get("alias", ""))
        sid = items.get("service_id", "")
        if alias and re.fullmatch(SID, sid) and env:
            yield (
                alias,
                sid,
                env,
                dict(
                    source_id=source["source_id"],
                    revision=source["revision"],
                    alias_line=n,
                    environment_line=env_line,
                    header_line=header_line,
                ),
            )


def contexts(lines):
    stack = []
    for n, line in enumerate(lines, 1):
        if head := HEADER.match(line):
            size = len(head[1])
            stack = [(s, i) for s, i in stack if s < size]
            stack.append((size, n))
        yield [i for _, i in stack]


def changed(before, after):
    # Match repeated identical lines by ordinal occurrence; a pure reorder stays empty.
    def side(lines, other):
        count = Counter(other)
        result = []
        for n, line in enumerate(lines, 1):
            if count[line] > 0:
                count[line] -= 1
            else:
                result.append(n)
        return result

    return side(before, after), side(after, before)


def contains(tokens, alias):
    return any(
        tokens[i : i + len(alias)] == alias for i in range(len(tokens) - len(alias) + 1)
    )


def bm25(query, docs):
    stats = [Counter([w for w in words(d) if w not in STOP]) for d in docs]
    if not stats:
        return []
    avg = max(1, sum(d.total() for d in stats) / len(stats))
    weights = {}
    for w in sorted(set(query) - STOP):
        df = sum(w in d for d in stats)
        if df:
            weights[w] = math.log1p((len(stats) - df + 0.5) / (df + 0.5))
    return [
        sum(
            weight * d[w] * 2.2 / (d[w] + 1.2 * (0.25 + 0.75 * d.total() / avg))
            for w, weight in weights.items()
            if w in d
        )
        for d in stats
    ]


def rank(case, typed_only=False):
    request = case["scope"]
    before, after = (case["runbook"][k] for k in ("before", "after"))
    docs = {"before": before, "after": after}
    dirty = dict(zip(docs, changed(before["lines"], after["lines"]), strict=True))
    result = dict(id=case["id"], status="needs_review", suggestions=[])
    if not any(dirty.values()):
        return dict(result, status="move_only")
    by_alias = defaultdict(list)
    for source in case["catalog"]:
        for alias, sid, env, bridge in catalog_rows(source, typed_only=typed_only):
            if env == request["environment"]:
                by_alias[alias].append((sid, bridge))
    detected = defaultdict(dict)
    for side, doc in docs.items():
        lines = doc["lines"]
        ctx = list(contexts(lines))
        tokenize_alias = raw_alias_words if typed_only else alias_words
        lex = [tokenize_alias(line) for line in lines]
        for change_n in dirty[side]:
            # Prefer alias literal on the changed line, otherwise nearest owning heading.
            scope_lines = list(dict.fromkeys([change_n, *reversed(ctx[change_n - 1])]))
            for alias in by_alias:
                found = next(
                    (n for n in scope_lines if contains(lex[n - 1], alias)), None
                )
                if found is not None:
                    detected[alias].setdefault(side, []).append((change_n, found))
    proposals = {}
    for alias, evidence in detected.items():
        local = by_alias[alias]
        ids = {sid for sid, _ in local}
        if len(ids) != 1:
            continue
        sid = next(iter(ids))
        bridge = min(
            (b for _, b in local),
            key=lambda b: (b["source_id"], b["revision"], b["alias_line"]),
        )
        candidates = [
            c
            for c in case["contracts"]
            if c["current"] is True
            and c["environment"] == request["environment"]
            and c["service_id"] == sid
        ]
        # If an ID has two current revisions, the contract is ambiguous.
        counts = Counter(c["contract_id"] for c in candidates)
        candidates = [c for c in candidates if counts[c["contract_id"]] == 1]
        refs = [
            (c, n, line)
            for c in candidates
            for n, line in enumerate(c["lines"], 1)
            if line.strip()
        ]
        if not refs:
            continue
        local_dirty = {side: [n for n, _ in evidence.get(side, [])] for side in docs}
        if len(detected) == 1:
            for side in docs:
                if not local_dirty[side] and len(dirty[side]) == 1:
                    local_dirty[side] = dirty[side].copy()
        query = [
            w
            for side, doc in docs.items()
            for n in local_dirty[side]
            for w in words(doc["lines"][n - 1])
        ]
        scores = bm25(query, [line for _, _, line in refs])
        alias_side = "after" if "after" in evidence else "before"
        alias_ref = dict(
            side=alias_side,
            line=evidence[alias_side][0][1],
            revision=docs[alias_side]["revision"],
        )
        exact_text = " ".join(
            doc["lines"][n - 1] for side, doc in docs.items() for n in local_dirty[side]
        )
        for (c, n, line), value in zip(refs, scores, strict=True):
            if re.search(
                r"(?<![\w.-])" + re.escape(c["contract_id"]) + r"(?![\w.-])", exact_text
            ):
                value += 8
            if value <= 0:
                continue
            runbook = dict(alias=alias_ref)
            for side, doc in docs.items():
                own = local_dirty[side]
                relevant = set(words(line)) - STOP
                runbook[side + "_line"] = (
                    min(
                        own,
                        key=lambda j: (
                            -len(relevant.intersection(words(doc["lines"][j - 1]))),
                            j,
                        ),
                    )
                    if own
                    else None
                )
                runbook[side + "_revision"] = doc["revision"]
            item = dict(
                contract_id=c["contract_id"],
                contract_revision=c["revision"],
                service_id=sid,
                contract_line=n,
                runbook=runbook,
                bridge=bridge,
            )
            key = (item["contract_id"], item["contract_revision"])
            previous = proposals.get(key)
            if previous is None or value > previous[0]:
                proposals[key] = (value, item)
    ordered = sorted(
        proposals.values(),
        key=lambda pair: (
            -pair[0],
            pair[1]["contract_id"],
            pair[1]["contract_revision"],
        ),
    )
    if ordered:
        result.update(
            status="suggestions", suggestions=[item for _, item in ordered[:3]]
        )
    return result


def unique_object(items):
    out = {}
    for key, value in items:
        if key in out:
            raise ValueError("duplicate JSON key")
        out[key] = value
    return out


def main():
    typed_only = sys.argv[2:] == ["--typed-only"]
    if sys.argv[2:] and not typed_only:
        raise SystemExit("use: baseline.py INPUT [--typed-only]")
    cases = json.loads(
        Path(sys.argv[1]).read_text(encoding="utf-8"), object_pairs_hook=unique_object
    )
    print(
        json.dumps(
            [rank(case, typed_only=typed_only) for case in cases],
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()

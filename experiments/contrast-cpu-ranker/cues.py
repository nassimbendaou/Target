import re
import unicodedata
from decimal import Decimal

FEATURES = ("role", "state", "order", "numeric", "polarity")
WORD = r"[a-z][a-z0-9-]*"
ACT = {
    "send": "send",
    "sent": "send",
    "envoie": "send",
    "envoye": "send",
    "transmis": "send",
    "forward": "send",
    "forwarded": "send",
    "transmit": "send",
    "receive": "receive",
    "received": "receive",
    "recu": "receive",
    "recoit": "receive",
    "deliver": "deliver",
    "delivered": "deliver",
    "livre": "deliver",
    "achemine": "deliver",
}
STATE = {
    "start": "started",
    "started": "started",
    "began": "started",
    "begin": "started",
    "demarre": "started",
    "commence": "started",
    "finish": "finished",
    "finished": "finished",
    "complete": "finished",
    "completed": "finished",
    "termine": "finished",
    "acheve": "finished",
    "fail": "failed",
    "failed": "failed",
    "echoue": "failed",
    "stop": "stopped",
    "stopped": "stopped",
    "arrete": "stopped",
    "pause": "paused",
    "paused": "paused",
    "suspendu": "paused",
}
NUM = r"[0-9]+(?:[.,][0-9]+)?"
OPS = {
    "at least": ">=",
    "at most": "<=",
    "more than": ">",
    "less than": "<",
    "exceed": ">",
    "exceeded": ">",
    "equal to": "=",
    "au moins": ">=",
    "au plus": "<=",
    "plus de": ">",
    "moins de": "<",
    "egal a": "=",
    ">=": ">=",
    "<=": "<=",
    ">": ">",
    "<": "<",
    "=": "=",
}


def alt(d):
    return (
        "(?:"
        + "|".join(re.escape(x) for x in sorted(d, key=lambda x: (-len(x), x)))
        + ")"
    )


ROLE = re.compile(
    rf"(?P<actor>{WORD})\s+(?:a\s+)?(?P<action>{alt(ACT)})\s+(?:the\s+|le\s+|la\s+|un\s+|une\s+)?(?P<object>{WORD})\s+(?:to|a|vers)\s+(?P<receiver>{WORD})"
)
STATE_RE = re.compile(
    rf"(?P<subject>{WORD})\s+(?:(?P<no>did not|didn\u0027t|never|not|n\u0027a pas|n a pas|ne s\u0027est pas)\s+|(?:a|has|est|was)\s+)?(?P<state>{alt(STATE)})"
)
ORDER = re.compile(
    rf"(?P<left>{WORD})\s+(?:(?:came|went|occurred|happened|arrived|arrive|survenu|passe)\s+)?(?P<order>before|after|avant|apres)\s+(?P<right>{WORD})"
)
NUMERIC = re.compile(
    rf"(?P<metric>{WORD})\s+(?:(?:was|is|est|etait|measured|mesure|stood at)\s+)?(?:(?P<op>{alt(OPS)})\s*)?(?P<num>{NUM})\s*(?P<unit>[a-z][a-z0-9]*|%)"
)


def normalized(text):
    return "".join(
        ch
        for ch in unicodedata.normalize("NFKD", text.casefold())
        if not unicodedata.combining(ch)
    ).replace("’", "'")


def clauses(text):
    for clause in re.split(r"[;!?]|\.(?:\s|$)|\n", normalized(text)):
        s = " ".join(clause.split()).strip(" .,!?:")
        # Remove only explicit question wrappers; leave every substantive token.
        for start in (
            "est-ce que ",
            "is it true that ",
            "was ",
            "did ",
            "does ",
            "is ",
        ):
            if s.startswith(start):
                s = s[len(start) :]
                break
        if s:
            yield s


def claims(text):
    out = {name: [] for name in ("role", "state", "order", "numeric")}
    for s in clauses(text):
        if m := ROLE.fullmatch(s):
            out["role"].append(
                (m["actor"], ACT[m["action"]], m["object"], m["receiver"])
            )
        if m := STATE_RE.fullmatch(s):
            out["state"].append((m["subject"], STATE[m["state"]], m["no"] is None))
        if m := ORDER.fullmatch(s):
            a, b = m["left"], m["right"]
            out["order"].append((b, a) if m["order"] in ("after", "apres") else (a, b))
        if m := NUMERIC.fullmatch(s):
            out["numeric"].append(
                (
                    m["metric"],
                    m["unit"],
                    OPS.get(m["op"] or "=", "="),
                    Decimal(m["num"].replace(",", ".")),
                )
            )
    return out


def determinate(items):
    values = set(items)
    return 1 if values == {1} else -1 if values == {-1} else 0


def relation(q, p, same, agree):
    # Multiple conflicting matches return 0; no link from cooccurrence.
    return determinate(
        determinate(1 if agree(a, b) else -1 for b in p if same(a, b)) for a in q
    )


def check(a, op, b):
    return {">=": a >= b, "<=": a <= b, ">": a > b, "<": a < b, "=": a == b}[op]


def features(query, passage):
    q, p = claims(query), claims(passage)
    role = relation(
        q["role"],
        p["role"],
        lambda a, b: a[1:3] == b[1:3] and {a[0], a[3]} == {b[0], b[3]},
        lambda a, b: a == b,
    )
    state = relation(
        q["state"], p["state"], lambda a, b: a[0] == b[0], lambda a, b: a[1] == b[1]
    )
    polarity = relation(
        q["state"], p["state"], lambda a, b: a[:2] == b[:2], lambda a, b: a[2] == b[2]
    )
    order = relation(
        q["order"], p["order"], lambda a, b: set(a) == set(b), lambda a, b: a == b
    )
    number = relation(
        q["numeric"],
        p["numeric"],
        lambda a, b: a[:2] == b[:2] and b[2] == "=",
        lambda a, b: check(b[3], a[2], a[3]),
    )
    return role, state, order, number, polarity


def gate_signal(matrix):
    # Shared per-query permission to attempt ranking, not validation of chosen evidence.
    return max(
        (sum(x == 1 for x in row) for row in matrix.values() if -1 not in row),
        default=0,
    )

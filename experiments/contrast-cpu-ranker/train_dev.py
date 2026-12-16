import json
from pathlib import Path

BLOCKS = [
    (
        "en",
        "exchange",
        "dispatch-en",
        "parcel-notes",
        "Did sable send parcel to topaz?",
        "Did topaz send parcel to sable?",
        "Sable sent parcel to topaz.",
        "Topaz sent parcel to sable.",
    ),
    (
        "fr",
        "exchange",
        "dispatch-fr",
        "token-notes",
        "Est-ce que dalia a transmis jeton a cytis ?",
        "Est-ce que cytis a transmis jeton a dalia ?",
        "Dalia a transmis jeton a cytis.",
        "Cytis a transmis jeton a dalia.",
    ),
    (
        "en",
        "sequencing",
        "order-en",
        "weather-ledger",
        "Was sleet before ember?",
        "Was sleet after ember?",
        "Sleet before ember.",
        "Ember before sleet.",
    ),
    (
        "fr",
        "sequencing",
        "order-fr",
        "material-ledger",
        "Est-ce que tulle avant silex ?",
        "Est-ce que tulle apres silex ?",
        "Tulle avant silex.",
        "Silex avant tulle.",
    ),
    (
        "en",
        "observation",
        "state-en",
        "iris-log",
        "Did iris start?",
        "Did iris finish?",
        "Iris started; iris not finished.",
        "Iris finished; iris not started.",
    ),
    (
        "fr",
        "observation",
        "state-fr",
        "satin-log",
        "Est-ce que satin commence ?",
        "Est-ce que satin termine ?",
        "Satin a commence; satin n’a pas termine.",
        "Satin a termine; satin n’a pas commence.",
    ),
    (
        "en",
        "bench",
        "number-en",
        "force-ledger",
        "Was torque at most 16 N?",
        "Was torque at least 16 N?",
        "Torque measured 14 N.",
        "Torque measured 18 N.",
    ),
    (
        "fr",
        "bench",
        "number-fr",
        "index-ledger",
        "Est-ce que indice au plus 25 ms ?",
        "Est-ce que indice au moins 25 ms ?",
        "Indice mesure 21 ms.",
        "Indice mesure 29 ms.",
    ),
]
DEV = [
    (
        "en",
        "cal-order",
        "cal-order-t",
        "cal-order-s",
        "Was rain before mist?",
        "Rain before mist.",
        "Mist before rain.",
        0,
    ),
    (
        "fr",
        "cal-number",
        "cal-number-t",
        "cal-number-s",
        "Est-ce que densite au moins 74 mg ?",
        "Densite mesure 78 mg.",
        "Densite mesure 71 mg.",
        0,
    ),
    (
        "en",
        "cal-role",
        "cal-role-t",
        "cal-role-s",
        "Did maple send key to larch?",
        "Maple sent card to larch.",
        "Larch sent key to maple.",
        None,
    ),
    (
        "fr",
        "cal-state",
        "cal-state-t",
        "cal-state-s",
        "Est-ce que herbier termine ?",
        "Herbier a commence.",
        "Herbier n’a pas termine.",
        None,
    ),
]


def sample(tag, i, text, p, q, meta, rotate=False):
    language, domain, template_family, source_family = meta
    common = dict(
        scope=f"synthetic-local-{tag}-{i}",
        date="2026-07-12",
        entity=f"synthetic-entity-{tag}-{i}",
    )
    refs = [f"source-{tag}-{i}-l", f"source-{tag}-{i}-r"]
    docs = [dict(**common, text=v, ref=r) for v, r in zip((p, q), refs, strict=True)]
    if rotate:
        docs.reverse()
    return dict(
        language=language,
        domain=domain,
        template_family=template_family,
        source_family=source_family,
        query=dict(**common, text=text),
        sources=docs,
    ), refs


train = []
feedback = []
for i, (*meta, q0, q1, p0, p1) in enumerate(BLOCKS, 1):
    assert len(p0) == len(p1)
    ids = [f"train-{i:02}-a", f"train-{i:02}-b"]
    for side, text in enumerate((q0, q1)):
        instance, refs = sample(
            "t63", i, text, p0, p1, meta, rotate=(i + side) % 2 == 0
        )
        train.append(dict(id=ids[side], **instance))
        feedback.append(
            dict(
                id=ids[side],
                twin_id=ids[1 - side],
                preferred_ref=refs[side],
                rejected_ref=refs[1 - side],
                decision="reviewed",
            )
        )
cal = []
key = []
for i, (*meta, q, p0, p1, preferred) in enumerate(DEV, 1):
    c, refs = sample("c63", i, q, p0, p1, meta, rotate=i % 2 == 0)
    ident = f"cal-{i:02}"
    cal.append(dict(id=ident, **c))
    key.append(
        dict(id=ident, expected_ref=None if preferred is None else refs[preferred])
    )
for name, rows in [
    ("training", train),
    ("feedback", feedback),
    ("calibration", cal),
    ("calibration-key", key),
]:
    Path(name + ".json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

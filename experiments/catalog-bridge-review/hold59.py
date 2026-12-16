import copy
import hashlib
import json
import random
import sys
from collections import Counter
from pathlib import Path

R = random.Random(590317)


def tag(prefix):
    return f"{prefix}-{R.getrandbits(44):011x}"


def rev(lines):
    return hashlib.sha256(("\n".join(lines) + "\n").encode()).hexdigest()


def doc(lines, **kw):
    return dict(**kw, revision=rev(lines), lines=lines)


terms = {
    "en": [
        ("Lantern test", "lamp warm-up", "seconds"),
        ("Seed vault", "tray capacity", "drawers"),
        ("Folio press", "binder dwell", "minutes"),
        ("Dome survey", "mirror tolerance", "arcseconds"),
        ("Kiln inspection", "glaze rest", "minutes"),
        ("Tide chart", "buoy delay", "seconds"),
        ("Reed trial", "intonation drift", "cents"),
        ("Studio slate", "frame hold", "frames"),
        ("Copper etching", "rinse interval", "seconds"),
        ("Ice cabinet", "gauge window", "minutes"),
        ("Canopy test", "panel separation", "millimeters"),
        ("Bead sorter", "hopper limit", "beads"),
    ],
    "fr": [
        ("Essai du prisme", "attente de mesure", "secondes"),
        ("Atelier poterie", "repos de la pâte", "minutes"),
        ("Colonne optique", "écart du miroir", "millimètres"),
        ("Chaîne textile", "capacité de bobine", "fils"),
        ("Vérification du dôme", "maintien d’image", "images"),
        ("Cage de résonance", "écart d’accordage", "cents"),
        ("Bain de cuivre", "intervalle de rinçage", "secondes"),
        ("Établi horloger", "tolérance du pivot", "micromètres"),
        ("Vitrine froide", "fenêtre de relevé", "minutes"),
        ("Armoire d’archives", "capacité du bac", "dossiers"),
        ("Maquette du port", "retard de balise", "secondes"),
        ("Banc de gravure", "temps de pose", "minutes"),
    ],
}
F = ["narrative", "table", "typed", "reassigned", "broken"]
out = []
gold = []
for fi, f in enumerate(F):
    for lang in ("en", "fr"):
        for j in range(6):
            en = lang == "en"
            title, metric, unit = terms[lang][(fi * 3 + j) % 12]
            cid = tag("item")
            ali = tag("alias")
            peer = tag("alias")
            svc = tag("svc")
            decoy = tag("svc")
            spare = tag("svc")
            env = ["development", "staging", "production"][(fi + j + (not en)) % 3]
            alt_env = "production" if env != "production" else "staging"
            old = R.randint(11, 76)
            new = old + R.randint(2, 13)

            def clause(n):
                return (
                    f"Record the {metric} at {n} {unit} before closing."
                    if en
                    else f"Consigner {metric} à {n} {unit} avant de clôturer."
                )

            ancillary = (
                ["Confirm the local instrument label.", "Leave the review sheet open."]
                if en
                else [
                    "Vérifier l’étiquette de l’instrument.",
                    "Laisser la fiche de revue ouverte.",
                ]
            )

            def linked(a, s, e):
                return f"alias={a} | service_id={s} | environment={e}"

            choose_heading = (fi + j) % 2 == 0

            def edited(n):
                if choose_heading:
                    return (
                        ancillary[:1]
                        + [f"## {title} ({ali})", clause(n)]
                        + ancillary[1:]
                    )
                return ancillary[:1] + [f"{ali}: {clause(n)}"] + ancillary[1:]

            b = doc(edited(old))
            a = doc(edited(new))
            line = 3 if choose_heading else 2
            aliaspos = 2
            headerline = None
            envline = None
            chosen = svc
            bit = j % 3
            if f == "narrative":
                true = (
                    [
                        f"In {env}, operators call service {svc} “{ali}”.",
                        f"The label “{ali}” denotes service {svc} only in {env}.",
                        f"The {env} registry assigns “{ali}” to service {svc}.",
                    ]
                    if en
                    else [
                        f"En {env}, les opérateurs appellent le service {svc} « {ali} ».",
                        f"Le nom « {ali} » désigne le service {svc} uniquement en {env}.",
                        f"Le registre {env} attribue « {ali} » au service {svc}.",
                    ]
                )[bit]
                unrelated = (
                    f"In {env}, service {decoy} is identified by “{peer}”."
                    if en
                    else f"En {env}, le service {decoy} est identifié par « {peer} »."
                )
                d = doc(
                    [ancillary[0], true, unrelated], source_id=tag("src"), current=True
                )
                ar = 2
            elif f in ("table", "reassigned"):
                if f == "reassigned":
                    chosen = decoy
                head = f"## Environment: {env}" if en else f"## Environnement : {env}"
                keys = (
                    [("Alias", "Service ID"), ("Service ID", "Alias")][j % 2]
                    if en
                    else [
                        ("Alias", "Identifiant service"),
                        ("Identifiant service", "Alias"),
                    ][j % 2]
                )

                def row(x, y):
                    if j % 2:
                        x, y = y, x
                    return f"| {x} | {y} |"

                data = [(ali, chosen), (peer, decoy if f == "table" else svc)]
                R.shuffle(data)
                lines = [
                    head,
                    "| " + " | ".join(keys) + " |",
                    "| --- | --- |",
                    *[row(*q) for q in data],
                    f"## {alt_env}",
                    "| " + " | ".join(keys) + " |",
                    "| --- | --- |",
                    row(ali, spare),
                ]
                d = doc(lines, source_id=tag("src"), current=True)
                ar = 4 + next(k for k, q in enumerate(data) if q[0] == ali)
                envline = 1
                headerline = 2
            else:
                values = [linked(ali, svc, env), linked(peer, decoy, env)]
                R.shuffle(values)
                ar = 1 + values.index(linked(ali, svc, env))
                d = doc(values, source_id=tag("src"), current=True)
            extra = doc(
                [linked(ali, spare, alt_env)], source_id=tag("src"), current=True
            )
            if f == "broken":
                vals = d["lines"][:]
                if j % 6 == 0:
                    vals[ar - 1] = linked(peer, svc, env)
                elif j % 6 == 1:
                    vals[ar - 1] = linked(ali, svc, alt_env)
                elif j % 6 == 2:
                    vals.append(linked(ali, decoy, env))
                elif j % 6 == 3:
                    pass  # the only matching catalog is stale below
                elif j % 6 == 4:
                    vals[ar - 1] = f"alias={ali} | environment={env}"
                else:
                    vals[ar - 1] = (
                        f"The old association {ali} → {svc} is explicitly revoked in {env}."
                        if en
                        else f"L’ancien lien {ali} → {svc} est explicitement révoqué en {env}."
                    )
                d = doc(vals, source_id=d["source_id"], current=(j % 6 != 3))
            seen_contract = doc(
                [ancillary[0], clause(old), ancillary[1]],
                contract_id=tag("ctr"),
                current=True,
                environment=env,
                service_id=chosen,
            )
            other = decoy if chosen == svc else svc
            candidates = [
                seen_contract,
                doc(
                    [clause(old)],
                    contract_id=tag("ctr"),
                    current=True,
                    environment=env,
                    service_id=other,
                ),
                doc(
                    [clause(new)],
                    contract_id=tag("ctr"),
                    current=True,
                    environment=alt_env,
                    service_id=chosen,
                ),
                doc(
                    [clause(old)],
                    contract_id=tag("ctr"),
                    current=False,
                    environment=env,
                    service_id=chosen,
                ),
            ]
            R.shuffle(candidates)
            catalog = [d, extra]
            R.shuffle(catalog)
            out.append(
                dict(
                    id=cid,
                    language=lang,
                    scope=dict(environment=env),
                    runbook=dict(before=b, after=a),
                    catalog=catalog,
                    contracts=candidates,
                )
            )
            links = (
                []
                if f == "broken"
                else [
                    dict(
                        contract_id=seen_contract["contract_id"],
                        contract_revision=seen_contract["revision"],
                        service_id=chosen,
                        contract_line=2,
                        runbook=dict(
                            before_line=line,
                            before_revision=b["revision"],
                            after_line=line,
                            after_revision=a["revision"],
                            alias=dict(
                                side="after", line=aliaspos, revision=a["revision"]
                            ),
                        ),
                        bridge=dict(
                            source_id=d["source_id"],
                            revision=d["revision"],
                            alias_line=ar,
                            environment_line=envline,
                            header_line=headerline,
                        ),
                    )
                ]
            )
            gold.append(
                dict(
                    id=cid,
                    family=f,
                    status="suggestions" if links else "needs_review",
                    suggestions=links,
                )
            )
for lang in ("en", "fr"):
    controls = [
        (x, y)
        for x, y in zip(out, gold, strict=True)
        if x["language"] == lang and y["family"] == "table"
    ]
    twins = [
        i
        for i, (x, y) in enumerate(zip(out, gold, strict=True))
        if x["language"] == lang and y["family"] == "reassigned"
    ]
    assert len(controls) == len(twins) == 6
    for i, (control, control_key) in zip(twins, controls, strict=True):
        x = copy.deepcopy(control)
        x["id"] = out[i]["id"]
        g = copy.deepcopy(control_key["suggestions"][0])
        previous = g["service_id"]
        (target,) = [
            c
            for c in x["contracts"]
            if c["current"]
            and c["environment"] == x["scope"]["environment"]
            and c["service_id"] != previous
        ]
        (d,) = [v for v in x["catalog"] if v["source_id"] == g["bridge"]["source_id"]]
        ar = g["bridge"]["alias_line"] - 1
        adjacent = ({3, 4} - {ar}).pop()
        assert (
            previous in d["lines"][ar] and target["service_id"] in d["lines"][adjacent]
        )
        d["lines"][ar] = d["lines"][ar].replace(previous, target["service_id"], 1)
        d["lines"][adjacent] = d["lines"][adjacent].replace(
            target["service_id"], previous, 1
        )
        d["revision"] = rev(d["lines"])
        g["bridge"]["revision"] = d["revision"]
        g.update(
            contract_id=target["contract_id"],
            contract_revision=target["revision"],
            service_id=target["service_id"],
            contract_line=1,
        )
        out[i] = x
        gold[i] = dict(
            id=x["id"], family="reassigned", status="suggestions", suggestions=[g]
        )
for x, y in zip(out, gold, strict=True):
    orig = y.pop("suggestions")
    y.pop("status")
    y["expected"] = orig
    y["family"] = {"reassigned": "permuted", "broken": "missing"}.get(
        y["family"], y["family"]
    )
    if orig:
        second = copy.deepcopy(orig[0])
        ar = second["runbook"]["alias"]
        assert x["runbook"]["before"]["lines"][ar["line"] - 1].find("alias-") >= 0
        ar.update(side="before", revision=x["runbook"]["before"]["revision"])
        orig.append(second)
F = ["narrative", "table", "typed", "permuted", "missing"]
paired = list(zip(out, gold, strict=True))
R.shuffle(paired)
out, gold = map(list, zip(*paired, strict=True))
assert len(out) == 60 == len({q["id"] for q in out})
assert Counter((x["language"], y["family"]) for x, y in paired) == Counter(
    {(language, f): 6 for language in terms for f in F}
)
for x, y in paired:
    assert set(x["scope"]) == {"environment"} and "family" not in x
    for g in y["expected"]:
        ctr = next(t for t in x["contracts"] if t["contract_id"] == g["contract_id"])
        assert (
            ctr["revision"] == g["contract_revision"]
            and ctr["environment"] == x["scope"]["environment"]
            and ctr["service_id"] == g["service_id"]
            and ctr["current"]
        )
        assert ctr["lines"][g["contract_line"] - 1]
        u = g["runbook"]
        b = x["runbook"]["before"]
        a = x["runbook"]["after"]
        assert (
            b["revision"] == u["before_revision"]
            and a["revision"] == u["after_revision"]
            and b["lines"][u["before_line"] - 1] != a["lines"][u["after_line"] - 1]
        )
        alias = u["alias"]
        src = x["runbook"][alias["side"]]
        assert (
            alias["revision"] == src["revision"]
            and "alias-" in src["lines"][alias["line"] - 1]
        )
        br = g["bridge"]
        d = next(t for t in x["catalog"] if t["source_id"] == br["source_id"])
        assert d["revision"] == br["revision"] and d["current"]
        assert g["service_id"] in d["lines"][br["alias_line"] - 1]
for path, data in zip(sys.argv[1:], [out, gold], strict=True):
    with Path(path).open("x", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False, indent=2)
        file.write("\n")

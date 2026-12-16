import json
import random
import re
import sys
from collections import Counter
from pathlib import Path

D = {
    "en": [
        (
            "At midday, Orin lent the prism to Sylva, who kept it.",
            "At midday, Sylva lent the prism to Orin, who kept it.",
            "Find the entry reporting Orin lent the prism to Sylva.",
            "Find the entry reporting Sylva lent the prism to Orin.",
        ),
        (
            "The cutting wheel was returned to Hadi by Enzo after inspection.",
            "The cutting wheel was returned to Enzo by Hadi after inspection.",
            "Find the entry reporting Enzo returned the cutting wheel to Hadi.",
            "Find the entry reporting Hadi returned the cutting wheel to Enzo.",
        ),
        (
            "The drying check was completed before the varnish check, not after.",
            "The varnish check was completed before the drying check, not after.",
            "Find the entry reporting the drying check before the varnish check.",
            "Find the entry reporting the varnish check before the drying check.",
        ),
        (
            "Viewed from the access hatch, the copper latch is left of the brass catch.",
            "Viewed from the access hatch, the brass catch is left of the copper latch.",
            "Find the entry placing the copper latch left of the brass catch when viewed from the access hatch.",
            "Find the entry placing the brass catch left of the copper latch when viewed from the access hatch.",
        ),
        (
            "Transfer register: destination ceramic bay; origin optical bay; item brass nozzle.",
            "Transfer register: destination optical bay; origin ceramic bay; item brass nozzle.",
            "Find the entry reporting transfer of the brass nozzle from optical bay to ceramic bay.",
            "Find the entry reporting transfer of the brass nozzle from ceramic bay to optical bay.",
        ),
        (
            "Iona was listed against the signal flag on the draft. The finalized record replaced her with Tess.",
            "Tess was listed against the signal flag on the draft. The finalized record replaced her with Iona.",
            "Find the entry in which Tess replaces Iona as the signal flag holder in the finalized record.",
            "Find the entry in which Iona replaces Tess as the signal flag holder in the finalized record.",
        ),
    ],
    "fr": [
        (
            "Nadir a confié le cadran à Alba, qui le conserve.",
            "Alba a confié le cadran à Nadir, qui le conserve.",
            "Trouver l’entrée où Nadir confie le cadran à Alba.",
            "Trouver l’entrée où Alba confie le cadran à Nadir.",
        ),
        (
            "Le double de la clé a été remis à Lyne par Sami après la réunion.",
            "Le double de la clé a été remis à Sami par Lyne après la réunion.",
            "Trouver l’entrée où Sami remet le double de la clé à Lyne.",
            "Trouver l’entrée où Lyne remet le double de la clé à Sami.",
        ),
        (
            "La pose du joint a suivi le relevé de cote, sans le précéder.",
            "Le relevé de cote a suivi la pose du joint, sans la précéder.",
            "Trouver l’entrée où la pose du joint suit le relevé de cote.",
            "Trouver l’entrée où le relevé de cote suit la pose du joint.",
        ),
        (
            "Mandat de contrôle : Dora mandate Lina pour vérifier le réservoir.",
            "Mandat de contrôle : Lina mandate Dora pour vérifier le réservoir.",
            "Trouver l’entrée où Dora mandate Lina pour vérifier le réservoir.",
            "Trouver l’entrée où Lina mandate Dora pour vérifier le réservoir.",
        ),
        (
            "Registre du prêt du moule : bénéficiaire Maël ; donateur Joël ; objet moule.",
            "Registre du prêt du moule : bénéficiaire Joël ; donateur Maël ; objet moule.",
            "Trouver le prêt du moule par Joël à Maël.",
            "Trouver le prêt du moule par Maël à Joël.",
        ),
        (
            "Le premier registre nommait Elsa responsable du pupitre. La version finale l’a remplacée par Nadia.",
            "Le premier registre nommait Nadia responsable du pupitre. La version finale l’a remplacée par Elsa.",
            "Trouver la version finale où Nadia remplace Elsa comme responsable du pupitre.",
            "Trouver la version finale où Elsa remplace Nadia comme responsable du pupitre.",
        ),
    ],
}
# Remove gender-dependent suffixes to preserve lexical symmetry.
D["fr"][2] = tuple(
    x.split(", sans ")[0] + "." if ", sans " in x else x for x in D["fr"][2]
)
NEG = {
    "en": [
        (
            "Find the entry reporting Keir loaned the dial to Tanya.",
            "Keir cleaned the dial that Tanya loaned to Remy.",
            "Tanya received a dial from Uma, not from Keir.",
        ),
        (
            "Find the entry placing the stencil check before the hinge check.",
            "The stencil check came before the cloth check.",
            "The hinge check came before the stencil check during a different rehearsal.",
        ),
        (
            "Find the entry reporting Lio returned the gasket to Soraya after lunch.",
            "Before lunch Lio returned the gasket to Soraya.",
            "After lunch Soraya returned the gasket to Lio.",
        ),
        (
            "Find the entry placing the orange lamp below the blue lamp from the door.",
            "From the door the orange lamp lies above the green lamp.",
            "From the rear the orange lamp lies below the blue lamp; no door view was recorded.",
        ),
        (
            "Find the entry reporting the current donor of the clamp is Ellis.",
            "Ellis was listed as donor of the clamp on the superseded draft.",
            "The current entry names Neri donor of the clamp; Ellis is the reviewer.",
        ),
        (
            "Find the entry reporting the zinc plate was sent from fitting to painting.",
            "The register logs the zinc plate in packing, with no transfer fields completed.",
            "A steel plate was sent from fitting to painting.",
        ),
    ],
    "fr": [
        (
            "Trouver l’entrée où Ilan a prêté le foret à Sacha.",
            "Ilan a contrôlé le foret que Sacha a prêté à Noam.",
            "Sacha a reçu le foret de Ruth, pas d’Ilan.",
        ),
        (
            "Trouver l’entrée où le relevé du cadran précède la purge.",
            "Le relevé du cadran précède le nettoyage.",
            "La purge précède le relevé du cadran lors d’une autre séance.",
        ),
        (
            "Trouver l’entrée où Mina confie le casque à Abel après midi.",
            "Avant midi Mina confie le casque à Abel.",
            "Après midi Abel confie le casque à Mina.",
        ),
        (
            "Trouver l’entrée plaçant le fil jaune à gauche du fil blanc depuis l’entrée.",
            "Depuis l’entrée le fil jaune se trouve à gauche du fil rouge.",
            "Depuis le fond le fil jaune se trouve à gauche du fil blanc ; le point de vue de l’entrée n’est pas noté.",
        ),
        (
            "Trouver l’entrée actuelle nommant Sara responsable du gabarit.",
            "Sara était responsable du gabarit dans la fiche retirée.",
            "La fiche actuelle nomme Rémi responsable du gabarit ; Sara a relu la fiche.",
        ),
        (
            "Trouver l’entrée où le lot de verre passe du polissage à l’emballage.",
            "Le lot de verre figure au contrôle ; aucun transfert n’est renseigné.",
            "Le lot de cuivre passe du polissage à l’emballage.",
        ),
    ],
}
R = random.Random(631337)
seen = set()
public = []
gold = []


def rid(prefix):
    s = f"{prefix}-{R.getrandbits(52):013x}"
    assert s not in seen
    seen.add(s)
    return s


def meta():
    return dict(
        scope=rid("synthetic-local-blind63"),
        date="2027-02-13",
        entity=rid("synthetic-entity-blind63"),
    )


def group():
    return dict(
        domain=rid("blind63-domain"),
        template_family=rid("blind63-template"),
        source_family=rid("blind63-source"),
    )


def bag(s):
    return Counter(re.findall(r"[^\W_]+", s.casefold()))


for lang, rs in D.items():
    for a, b, q1, q2 in rs:
        assert (bag(a), len(a)) == (bag(b), len(b)), (a, b)
        assert (bag(q1), len(q1)) == (bag(q2), len(q2)), (q1, q2)
        m = meta()
        g = group()
        ids = [rid("blind63-case"), rid("blind63-case")]
        pool = [dict(ref=rid("source-blind63"), **m, text=x) for x in (a, b)]
        for i, q in enumerate((q1, q2)):
            visible = pool[:]
            if R.getrandbits(1):
                visible.reverse()
            public.append(
                dict(
                    id=ids[i],
                    language=lang,
                    **g,
                    query=dict(**m, text=q),
                    sources=visible,
                )
            )
            gold.append(
                dict(id=ids[i], twin_id=ids[1 - i], expected_ref=pool[i]["ref"])
            )
for lang, rs in NEG.items():
    for q, a, b in rs:
        m = meta()
        case = rid("blind63-case")
        pool = [dict(ref=rid("source-blind63"), **m, text=x) for x in (a, b)]
        R.shuffle(pool)
        public.append(
            dict(
                id=case, language=lang, **group(), query=dict(**m, text=q), sources=pool
            )
        )
        gold.append(dict(id=case, twin_id=None, expected_ref=None))
parts = list(zip(public, gold, strict=True))
R.shuffle(parts)
public, gold = map(list, zip(*parts, strict=True))
assert len(parts) == 36
by = {x["id"]: x for x in public}
key = {x["id"]: x for x in gold}
assert len(by) == len(key) == 36
for x, y in parts:
    assert set(x) == {
        "id",
        "language",
        "domain",
        "template_family",
        "source_family",
        "query",
        "sources",
    }
    assert len(x["sources"]) == 2 and all(
        all(s[f] == x["query"][f] for f in ("entity", "scope", "date"))
        for s in x["sources"]
    )
    if y["twin_id"]:
        t = by[y["twin_id"]]
        z = key[t["id"]]
        assert z["twin_id"] == x["id"] and z["expected_ref"] != y["expected_ref"]
        assert sorted(x["sources"], key=lambda s: s["ref"]) == sorted(
            t["sources"], key=lambda s: s["ref"]
        )
        assert y["expected_ref"] in {s["ref"] for s in x["sources"]}
    assert len(x["query"]["text"]) <= 1200 and all(
        len(s["text"]) <= 1200 for s in x["sources"]
    )
assert Counter((x["language"], y["twin_id"] is not None) for x, y in parts) == Counter(
    {("en", True): 12, ("fr", True): 12, ("en", False): 6, ("fr", False): 6}
)
for path, data in zip(sys.argv[1:], [public, gold], strict=True):
    with Path(path).open("x", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False, indent=2)
        file.write("\n")

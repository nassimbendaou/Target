import json
import random
import sys
from collections import Counter
from pathlib import Path

D = {
    ("en", "paraphrase"): [
        (
            "Was the weather vane free to swivel after the icing?",
            "Once the frost melted, the wind indicator turned without resistance.",
            "The weather vane had a cracked bracket before the icing; the bracket was logged for inspection.",
        ),
        (
            "Did the choir platform wobble after the scenery was fitted?",
            "Once the set was mounted, the riser stayed steady under foot.",
            "The choir platform wobbled before scenery loading; no later stability result is in this note.",
        ),
        (
            "Was moss cleared from the spillway screen?",
            "The crew peeled the green mat off the overflow grille.",
            "Moss was cleared from the walkway, not the spillway screen.",
        ),
        (
            "Did the camera pod acquire a clear view of the full dial?",
            "The lens housing framed the entire gauge face with no obstruction.",
            "A full dial was fitted to the camera pod; the viewing check covered only its lower half.",
        ),
        (
            "Who applied the blue witness mark to the axle collar?",
            "Rina painted the cobalt stripe across the shaft ring.",
            "Rina inspected the axle collar after the blue witness mark was applied.",
        ),
        (
            "Was the irrigation manifold left dry before packing?",
            "The water distributor was fully drained prior to boxing.",
            "The irrigation manifold was wiped on the outside after packing.",
        ),
        (
            "How long was the paper ribbon held under tension?",
            "The strip stayed taut for a quarter of a minute.",
            "The paper ribbon was tensioned again after a fifteen-minute break.",
        ),
        (
            "Did the gallery fan quiet down after the bearing change?",
            "With the new bush installed, the ventilator’s rattle disappeared.",
            "The gallery fan was quiet before bearing change, as recorded on the outgoing inspection.",
        ),
        (
            "Was a protective film still on the trial lens?",
            "The transparent packing skin had not been peeled off the test optic.",
            "The protective film was discarded from the spare lens.",
        ),
        (
            "Did the ceramic tile move after the clamp was loosened?",
            "The glazed square stayed put when the grip was released.",
            "The ceramic tile moved while the clamp was tightened earlier.",
        ),
        (
            "Where did the damaged yoke end up?",
            "The bent fork-shaped coupling was taken to the mezzanine repair bench.",
            "The damaged yoke was tagged at the loading door before it was moved.",
        ),
        (
            "Did the soft-close latch stop bouncing?",
            "After adjustment, the catch settled without rebounding.",
            "The soft-close latch bounced on the first attempt before adjustment.",
        ),
    ],
    ("fr", "paraphrase"): [
        (
            "La plaque a-t-elle glissé après le retrait de la cale ?",
            "Une fois l’entretoise enlevée, le panneau est resté immobile.",
            "La plaque a glissé pendant la pose de la cale la veille.",
        ),
        (
            "Le tube a-t-il été vidé avant sa mise en caisse ?",
            "Le conduit ne contenait plus de liquide au moment de l’emballage.",
            "Le tube a été vidé après la mise en caisse pour corriger une fuite.",
        ),
        (
            "Qui a tracé le repère vert sur le moyeu ?",
            "Ilyas a peint le trait émeraude sur la pièce centrale de la roue.",
            "Ilyas a contrôlé le repère vert sur le moyeu sans le tracer.",
        ),
        (
            "L’écran est-il resté lisible au soleil ?",
            "En pleine lumière, les caractères de l’afficheur se distinguaient encore.",
            "L’écran a été testé à l’ombre après l’exposition au soleil.",
        ),
        (
            "Le rail était-il aligné après le remplacement du support ?",
            "Une fois le nouvel appui monté, les bords du guide se trouvaient dans le même axe.",
            "Le rail a été aligné avant remplacement du support.",
        ),
        (
            "Où est rangée la poignée fendue ?",
            "La pièce de préhension cassée est au casier du haut de l’atelier.",
            "La poignée fendue a été signalée au casier du bas avant son déplacement.",
        ),
        (
            "Le capot a-t-il cessé de vibrer lors du dernier essai ?",
            "Au contrôle final, l’enveloppe ne tremblait plus.",
            "Le capot vibrait au premier essai, avant serrage.",
        ),
        (
            "L’eau est-elle passée à travers la grille après nettoyage ?",
            "Lorsque le tamis a été dégagé, le liquide s’est écoulé librement.",
            "L’eau a stagné devant la grille avant nettoyage.",
        ),
        (
            "Combien de temps la corde a-t-elle été maintenue tendue ?",
            "Le câble est resté sous effort pendant une demi-minute.",
            "La corde a été tendue après une pause de trente minutes.",
        ),
        (
            "Le vernis a-t-il été retiré de la lentille de contrôle ?",
            "La couche transparente demeure sur l’optique d’essai.",
            "Le vernis a été retiré de la lentille de rechange.",
        ),
        (
            "La bobine a-t-elle atteint la position haute avant le signal ?",
            "Le rouleau est arrivé en butée supérieure, puis le témoin s’est allumé.",
            "La bobine est montée après le signal lors de l’essai précédent.",
        ),
        (
            "Le bruit du ventilateur a-t-il disparu avec le palier neuf ?",
            "Depuis la pose du nouveau coussinet, le souffleur ne claque plus.",
            "Le bruit du ventilateur a disparu avant la pose du palier neuf à vide.",
        ),
    ],
    ("en", "exact"): [
        (
            "What clamp pressure was recorded on the final pass?",
            "Clamp pressure was 82 kPa on the final pass.",
            "Clamp pressure was 28 kPa on the first pass.",
        ),
        (
            "Which tray number was sealed?",
            "Tray number 14 was sealed.",
            "Tray number 41 was inspected but not sealed.",
        ),
        (
            "Is the hinge pin present on the left assembly?",
            "The hinge pin is present on the left assembly.",
            "The hinge pin is missing on the right assembly.",
        ),
        (
            "What was the curing temperature of the blue batch?",
            "The curing temperature of the blue batch was 59°C.",
            "The curing temperature of the amber batch was 95°C.",
        ),
        (
            "Was the reference notch cleaned before the scan?",
            "The reference notch was cleaned before the scan.",
            "The spare notch was cleaned after the scan.",
        ),
        (
            "Who closed the lower test hatch at noon?",
            "Dara closed the lower test hatch at noon.",
            "Dara opened the upper test hatch at noon.",
        ),
    ],
    ("fr", "exact"): [
        (
            "Quelle tension est notée au dernier passage ?",
            "La tension au dernier passage était de 24 V.",
            "La tension au premier passage était de 42 V.",
        ),
        (
            "Le collier supérieur a-t-il été serré ?",
            "Le collier supérieur a été serré.",
            "Le collier inférieur n’a pas été serré.",
        ),
        (
            "Quelle éprouvette a été pesée après la purge ?",
            "L’éprouvette 17 a été pesée après la purge.",
            "L’éprouvette 71 a été pesée avant la purge.",
        ),
        (
            "Quel opérateur a fermé le volet gauche à midi ?",
            "Nora a fermé le volet gauche à midi.",
            "Nora a ouvert le volet droit à midi.",
        ),
        (
            "La lumière rouge est-elle apparue pendant le test sec ?",
            "La lumière rouge est apparue pendant le test sec.",
            "La lumière verte est apparue pendant le test humide.",
        ),
        (
            "Quelle durée est enregistrée pour le cycle de maintien ?",
            "La durée enregistrée pour le cycle de maintien est de 39 secondes.",
            "La durée enregistrée pour le cycle de refroidissement est de 93 secondes.",
        ),
    ],
    ("en", "absent"): [
        (
            "Was the felt pad replaced after the leak test?",
            None,
            "The felt pad was examined after the leak test; this entry records a photo only.",
        ),
        (
            "Who emptied the catch tray at dusk?",
            None,
            "Mina inspected the catch tray at dusk and emptied it before lunch.",
        ),
        (
            "What width did the rear comb have after machining?",
            None,
            "The rear comb was machined; the final width logged here is for the front comb.",
        ),
        (
            "Was the reset lever tied down before shipment?",
            None,
            "The reset lever was tied down before shipment.",
        ),
        (
            "Which sample tray held the cracked glaze?",
            None,
            "Sample tray twelve held the cracked glaze.",
        ),
        (
            "How long did the dye bath stay above forty degrees?",
            None,
            "The dye bath stayed above forty degrees for nine minutes.",
        ),
    ],
    ("fr", "absent"): [
        (
            "Qui a essuyé le tambour après le rinçage ?",
            None,
            "Elsa a photographié le tambour après le rinçage et l’a essuyé avant le rinçage.",
        ),
        (
            "Quel poids a été relevé sur le mât avant montage ?",
            None,
            "Le mât a été préparé avant montage ; le poids inscrit concerne le socle.",
        ),
        (
            "Le volet est-il resté fermé après le contrôle?",
            None,
            "Le volet a été fermé avant le contrôle ; la fiche suivante indique seulement la date.",
        ),
        (
            "Le bouchon a-t-il été retiré avant l’expédition ?",
            None,
            "Le bouchon a été retiré avant l’expédition.",
        ),
        (
            "Quel panier contenait le cordon brûlé ?",
            None,
            "Le panier sept contenait le cordon brûlé.",
        ),
        (
            "À quelle fréquence tournait la platine après réglage ?",
            None,
            "La platine tournait à trente tours par minute après réglage.",
        ),
    ],
}
R = random.Random(610740)
inputs = []
expected = []
seen = set()


def ref(prefix):
    h = f"{prefix}-{R.getrandbits(56):014x}"
    assert h not in seen
    seen.add(h)
    return h


for (lang, f), items in D.items():
    for j, (question, hit, confuser) in enumerate(items):
        cid = ref("q61")
        scope = ref("synthetic-local-blind61")
        entity = ref("synthetic-entity-blind61")
        date = f"2027-01-{j + 1:02}"
        primary = dict(scope=scope, date=date, entity=entity)
        other_entity = ref("synthetic-entity-blind61")
        offscope = ref("synthetic-local-blind61")
        family_domain = ref("blind61-domain")
        family_template = ref("blind61-template")
        family_source = ref("blind61-source")

        def src(text, **swap):
            return dict(ref=ref("source-blind61"), **(primary | swap), text=text)

        gold = []
        if hit is not None:
            answer = src(hit)
            gold = [answer["ref"]]
            pool = [
                answer,
                src(confuser),
                src(question, scope=offscope),
                src(hit, date="2026-12-01"),
                src(question, entity=other_entity),
            ]
        elif j < 3:
            weak = (
                "The sheet was opened for review; no result was entered."
                if lang == "en"
                else "La fiche a été ouverte pour revue ; aucun résultat n’a été saisi."
            )
            pool = [
                src(confuser),
                src(weak),
                src(question, scope=offscope),
                src(question, date="2026-12-01"),
                src(question, entity=other_entity),
            ]
        else:
            pool = [
                src(confuser, entity=other_entity),
                src(confuser, date="2026-12-01"),
                src(confuser, scope=offscope),
                src(question, scope=offscope),
                src(question, entity=other_entity),
            ]
        R.shuffle(pool)
        inputs.append(
            dict(
                id=cid,
                language=lang,
                domain=family_domain,
                template_family=family_template,
                source_family=family_source,
                query=dict(**primary, text=question),
                sources=pool,
            )
        )
        expected.append(dict(id=cid, family=f, expected_refs=gold))
pairs = list(zip(inputs, expected, strict=True))
R.shuffle(pairs)
inputs, expected = map(list, zip(*pairs, strict=True))
assert len(inputs) == 48 == len({x["id"] for x in inputs})
assert Counter((x["language"], y["family"]) for x, y in pairs) == Counter(
    {
        (language, f): (12 if f == "paraphrase" else 6)
        for language in ("en", "fr")
        for f in ("paraphrase", "exact", "absent")
    }
)
for x, y in pairs:
    assert (
        set(x)
        == {
            "id",
            "language",
            "domain",
            "template_family",
            "source_family",
            "query",
            "sources",
        }
        and len(x["sources"]) == 5
    )
    admissible = {
        s["ref"]
        for s in x["sources"]
        if all(s[k] == x["query"][k] for k in ("scope", "date", "entity"))
    }
    assert set(y["expected_refs"]) <= admissible
    assert bool(y["expected_refs"]) == (y["family"] != "absent") and (
        len(admissible) == 2 or y["family"] == "absent" and not admissible
    )
for path, data in zip(sys.argv[1:], [inputs, expected], strict=True):
    with Path(path).open("x", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False, indent=2)
        file.write("\n")

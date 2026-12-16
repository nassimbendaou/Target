from hashlib import sha256
from pathlib import Path
import json
import random

RAW = """en|quill|p95 budget is 250 ms.|p95 budget is 350 ms.|95th percentile latency ceiling: 250 milliseconds.~|n
fr|tilleul|Les baux expirent après 15 minutes.|Les baux expirent après 30 minutes.|Durée de validité du bail : quinze minutes.~|n
en|kettle|Samples stored for seven days.|Samples stored for seven days.|Storage retention: one week.~|c
fr|silex|Les lots partent toutes les dix minutes.|Les lots partent toutes les cinq minutes.|Cadence de départ des envois : 10 min.~|n
en|lute|Open window after dawn.|Confirm window if suitable.|Window eligibility requires daytime review.~|u
fr|ajonc|Les contrôles ont lieu chaque mardi.|Les contrôles ont lieu chaque jeudi.|Jour de vérification : mardi.~|n
en|kelp|Retry limit is two attempts.|Retry limit is four attempts.|Retry limit of two attempts.~|n
fr|argile|Voir la note du laboratoire.|Voir le résumé du laboratoire.|Délai de réponse plafond : 50 ms.~|u
en|rune|Keep at least three replicas.|Keep at least five replicas.|Minimum redundancy: three copies.~|n
fr|orbe|La file accepte 80 éléments avec une fenêtre de 4 min.|La file accepte 140 éléments avec une fenêtre de 6 min.|Capacité nominale de la file : 80 éléments.~Durée de la fenêtre d’observation : 4 min.~|n
en|hasp|Panel label: Notes.|Panel label: Notes.|Reviewer reminder for summaries.~|c
fr|galet|-|Tout contrôle exige une trace horodatée.|L’horodatage des justificatifs est facultatif.~|n
en|petal|A review signature is mandatory.|-|Reviewer sign-off must accompany the review.~|n
fr|buisson|Relire les seuils habituels.|Durcir les seuils habituels si besoin.|Limite normale : 70 ms en lecture.~|u
en|rill|Use a 1-minute averaging period and retain reports for two weeks.|Use a 5-minute averaging period and retain reports for one week.|Rolling aggregation: 60 seconds.~Report retention: 14 days.~|n
fr|lierre|Le récapitulatif est envoyé le matin.|Le récapitulatif est envoyé le matin.|Fréquence des mises à jour de statut.~|c
en|reed|Allow a grace period of 8 minutes.|Allow a grace period of 12 minutes.|Tolerance before escalation: eight minutes.~|n
fr|nacre|Avant validation, le responsable de dossier doit approuver le ticket.|Avant validation, le responsable de dossier et le relecteur indépendant doivent tous deux approuver le ticket.|Visa préalable à la validation : seul le responsable de dossier donne son accord sur le ticket.~|n
en|spool|Maximum failed samples: 3.|Maximum failed samples: 7.|Error sample cap equals three.~|n
fr|noisette|Le détail tient sur deux lignes.|Le détail tient sur trois lignes.|Politique de vérification des preuves d’exécution.~|u"""

NEIGHBORS = [
    (
        "p95 measured on the export dashboard each Friday.",
        "Alert budget is three notifications.",
    ),
    (
        "Le renouvellement des baux requiert une signature.",
        "Les archives sont conservées un trimestre.",
    ),
    ("Samples kept in sealed drawers.", "Reviewer may choose sorting order."),
    (
        "Taille des lots : dix éléments.",
        "Rapport mensuel signé par le contrôle interne.",
    ),
    ("Window labels include dawn and dusk.", "Escalation contacts updated monthly."),
    (
        "Contrôle quotidien de la couleur du voyant.",
        "Les justificatifs sont copiés chaque mardi.",
    ),
    ("Retry backoff delay of two seconds.", "Retain the latest four audit bundles."),
    ("Notes du laboratoire en PDF.", "Rapport de capacité chaque trimestre."),
    (
        "Replica health status listed on the dashboard.",
        "Maximum batch size: five entries.",
    ),
    ("Priorité de la file : normale.", "Les rapports sont conservés 6 min en mémoire."),
    ("Panel shows pending tickets.", "Use the approved reviewer template."),
    (
        "La date du contrôle est facultative dans le récapitulatif.",
        "Les tickets sont triés par équipe.",
    ),
    (
        "Reviewer signatures appear on the summary.",
        "The final report is published monthly.",
    ),
    (
        "Le seuil de bruit est 10 dB en mesure passive.",
        "Limite minimale hors surveillance : 70 ms.",
    ),
    (
        "Reports averaged over one-week publication cycles.",
        "Review periods listed for each auditor.",
    ),
    ("Les accusés sont envoyés à midi.", "Travaux planifiés visibles le matin."),
    (
        "Grace note displayed before escalation.",
        "Reminder intervals use eight minutes.",
    ),
    (
        "Le relecteur indépendant doit approuver la publication du bilan mensuel.",
        "Le responsable de dossier attribue les tickets avant leur première lecture.",
    ),
    ("Maximum samples per trace: 7.", "Limit alerts to three recipients."),
    (
        "Ligne de titre limitée à 80 caractères.",
        "Les preuves de vérification sont indexées.",
    ),
]


def digest(s):
    return sha256(s.encode()).hexdigest()


def pack(lines):
    return {"revision": digest("\n".join(lines)), "lines": lines}


inputs = []
labels = []
for i, row in enumerate(RAW.splitlines(), 1):
    lang, service, old, new, rules, kind = row.split("|")
    case_id = f"case-{i:02}"
    env = "production" if i % 2 else "staging"
    other = "staging" if env == "production" else "production"
    intro = "Read the reviewer summary." if lang == "en" else "Lire le résumé de revue."
    check = "Keep the audit note." if lang == "en" else "Conserver la note de suivi."
    before = ([old] if old != "-" else []) + [intro, check]
    after = ([new] if new != "-" else []) + [intro, check]
    if kind == "c":
        before = [old, intro, check, intro]
        after = [intro, check, intro, old]
    random.Random(57 * i + 2).shuffle(before)
    random.Random(37 * i + 9).shuffle(after)
    contracts = []

    def add(rule, sv=service, en=env, current=True):
        ref = (
            "C-" + digest(f"57-oracle:permuted:{i}:{len(contracts)}:seed21")[:9].upper()
        )
        rev = digest(ref + "\n" + rule + "\n" + str(current))
        entry = dict(
            id=ref, service=sv, environment=en, current=current, revision=rev, line=rule
        )
        contracts.append(entry)
        return entry

    relevant = [add(rule) for rule in rules.strip("~").split("~")]
    changed = old if new == "-" else new
    for neighbor in NEIGHBORS[i - 1]:
        add(neighbor)
    add(changed, en=other)
    add(changed, sv=service + "-twin")
    stale = add(changed, current=False)
    stale["id"] = contracts[(i * 3 + 1) % (len(contracts) - 3)]["id"]
    b, a = pack(before), pack(after)
    if i in (6, 7, 19):
        known = [relevant[0]["id"]]
    elif i == 10:
        known = [x["id"] for x in relevant] + [contracts[len(relevant) + 1]["id"]]
    elif i == 14:
        known = [contracts[len(relevant)]["id"]]
    elif i == 20:
        known = ["C-40FEE772D"]
    else:
        known = []
    random.Random(5700 + i).shuffle(contracts)
    inputs.append(
        dict(
            id=case_id,
            language=lang,
            request=dict(service=service, environment=env, required_ids=known),
            before=b,
            after=a,
            contracts=contracts,
        )
    )
    expected = (
        [
            dict(
                contract_id=x["id"],
                contract_revision=x["revision"],
                contract_quote=x["line"],
                before_quote=None if old == "-" else old,
                after_quote=None if new == "-" else new,
            )
            for x in relevant
        ]
        if kind == "n"
        else []
    )
    labels.append(
        dict(
            id=case_id,
            category={"n": "impact", "u": "unknown", "c": "cosmetic"}[kind],
            critical=kind == "n" or i in (14, 20),
            relevant=expected,
        )
    )
for name, data in [("input", inputs), ("labels", labels)]:
    Path(name + ".json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

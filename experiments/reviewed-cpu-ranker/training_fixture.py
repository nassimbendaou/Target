import json
from pathlib import Path

# These explicit human-readable preferences select the first passage.
TRAIN = [
    (
        "en",
        "backup",
        "snapshot",
        "worker-log",
        "When did the copy begin?",
        "The copy started at 07:10 UTC.",
        "Check the copy begin field in the dashboard.",
    ),
    (
        "fr",
        "backup",
        "snapshot",
        "worker-log",
        "Quand la copie a-t-elle commencé ?",
        "La copie a démarré à 07 h 10.",
        "Le panneau affiche le champ copie commencé.",
    ),
    (
        "en",
        "backup",
        "restore",
        "operator-note",
        "Was the restore finished?",
        "Restore completed at 09:00 UTC.",
        "Restore finished is a column in the monthly report.",
    ),
    (
        "fr",
        "backup",
        "restore",
        "operator-note",
        "La restauration est-elle terminée ?",
        "La restauration est achevée depuis midi.",
        "Consulter le champ restauration terminée.",
    ),
    (
        "en",
        "scheduler",
        "queue",
        "schedule-log",
        "Was the job pending?",
        "Job 81 was queued until midday.",
        "Pending job label changed to amber.",
    ),
    (
        "fr",
        "scheduler",
        "queue",
        "schedule-log",
        "Le travail est-il resté en attente ?",
        "Le travail 81 est resté dans la file jusqu’à midi.",
        "Le texte en attente du travail s’affiche en jaune.",
    ),
    (
        "en",
        "scheduler",
        "cancel",
        "control-registry",
        "Which scheduled operation was skipped?",
        "The scheduled rotation was omitted.",
        "The skipped scheduled operation column is hidden.",
    ),
    (
        "fr",
        "scheduler",
        "cancel",
        "control-registry",
        "Quel contrôle a été ignoré ?",
        "Le contrôle de rotation a été sauté.",
        "Le rapport nomme la colonne contrôle ignoré.",
    ),
    (
        "en",
        "laboratory",
        "bench",
        "lab-receipt",
        "Did the sample calibration fail?",
        "Sample calibration returned an error.",
        "The sample calibration fail chart was created.",
    ),
    (
        "fr",
        "laboratory",
        "bench",
        "lab-receipt",
        "Le calibrage est-il en échec ?",
        "Le calibrage a donné une erreur.",
        "Le champ calibrage en échec existe dans la grille.",
    ),
    (
        "en",
        "laboratory",
        "approval",
        "lab-journal",
        "Was the sample authorized?",
        "The sample was approved before the review.",
        "The authorized sample column now sorts by name.",
    ),
    (
        "fr",
        "laboratory",
        "approval",
        "lab-journal",
        "Le prélèvement a-t-il été autorisé ?",
        "Le prélèvement a été approuvé.",
        "Le champ prélèvement autorisé porte un astérisque.",
    ),
    (
        "en",
        "archives",
        "deadline",
        "clerk-diary",
        "Did the file time out?",
        "The file reached its deadline without completion.",
        "The file time out field was made prominent.",
    ),
    (
        "fr",
        "archives",
        "deadline",
        "clerk-diary",
        "Le délai du dossier est-il expiré ?",
        "Le dossier a atteint son expiration.",
        "La colonne délai expiré a changé de couleur.",
    ),
    (
        "en",
        "archives",
        "retry",
        "archive-receipt",
        "Was the record retried?",
        "The record was sent on a second retry.",
        "A retried record sample appears in the help tab.",
    ),
    (
        "fr",
        "archives",
        "retry",
        "archive-receipt",
        "Y a-t-il eu une relance du registre ?",
        "Un réessai du registre a été effectué.",
        "Relance du registre est un exemple de titre.",
    ),
]
DEV = [
    (
        "en",
        "orchard-dev",
        "pump-dev",
        "green-dev",
        "When did the pump start?",
        "The pump began at noon.",
        "The pump start field disappeared.",
    ),
    (
        "fr",
        "orchard-dev",
        "pump-dev",
        "green-dev",
        "Quand la pompe a démarré ?",
        "La pompe a commencé à midi.",
        "La case pompe démarré est grisée.",
    ),
    (
        "en",
        "ferry-dev",
        "cabin-dev",
        "blue-dev",
        "Was the cabin check complete?",
        "Cabin check finished at noon.",
        "Cabin check complete is a field.",
    ),
    (
        "fr",
        "ferry-dev",
        "cabin-dev",
        "blue-dev",
        "Le contrôle cabine est-il achevé ?",
        "Le contrôle cabine est terminé.",
        "Le libellé contrôle cabine achevé est tronqué.",
    ),
]


def make(rows, data_name):
    cases = []
    feedback = []
    for i, (lang, domain, temp, fam, q, p, r) in enumerate(rows, 1):
        cid = f"{data_name}-{i:02}"
        info = dict(
            scope="synthetic-local-" + cid,
            date="2026-03-01",
            entity="synthetic-entity-" + cid,
        )
        refs = [
            "source-" + cid + "-a",
            "source-" + cid + "-b",
            "source-" + cid + "-wrong",
        ]
        first, second = (r, p) if i % 2 else (p, r)
        sources = [
            dict(**info, ref=ref, text=text)
            for ref, text in zip(refs, (first, second, p), strict=True)
        ]
        sources[2]["entity"] = "synthetic-entity-wrong"
        if i % 3 == 0:
            sources.reverse()
        cases.append(
            dict(
                id=cid,
                language=lang,
                domain=domain,
                template_family=temp,
                source_family=fam,
                query=dict(**info, text=q),
                sources=sources,
            )
        )
        feedback.append(
            dict(
                id=cid,
                preferred_ref=refs[1 if i % 2 else 0],
                rejected_ref=refs[0 if i % 2 else 1],
                decision="reviewed",
            )
        )
    return cases, feedback


train, feedback = make(TRAIN, "training")
dev, dev_key = make(DEV, "dev")
feedback += [
    dict(feedback[0], decision="click"),
    dict(feedback[1], preferred_ref="source-training-02-wrong"),
    dict(feedback[2]),
]
for file, data in [
    ("training.json", train),
    ("feedback.json", feedback),
    ("dev.json", dev),
    ("dev-key.json", dev_key),
]:
    Path(file).write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

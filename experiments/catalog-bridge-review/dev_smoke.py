from baseline import rank


def case(catalog, before=None, after=None, *, current=True):
    return dict(
        id="dev-1",
        language="fr",
        scope=dict(environment="staging"),
        runbook=dict(
            before=dict(
                revision="rb-old",
                lines=before
                if before is not None
                else ["## Étoile Nord", "Latency limit 18 ms."],
            ),
            after=dict(
                revision="rb-new",
                lines=after
                if after is not None
                else ["## Étoile Nord", "Latency limit 27 ms."],
            ),
        ),
        catalog=[
            dict(source_id="cat-a", revision="cat-rev", current=current, lines=catalog)
        ],
        contracts=[
            dict(
                contract_id="C-staging",
                revision="c-r1",
                current=True,
                environment="staging",
                service_id="svc-star",
                lines=["Latency limit in milliseconds."],
            ),
            dict(
                contract_id="C-prod",
                revision="c-r2",
                current=True,
                environment="production",
                service_id="svc-star",
                lines=["Latency limit in milliseconds."],
            ),
        ],
    )


for src, expected in [
    (
        ["alias=Etoile Nord | service_id=svc-star | environment=staging"],
        (1, None, None),
    ),
    (
        [
            "## Staging",
            "| Service ID | Nom de l’alias |",
            "| --- | --- |",
            "| svc-star | Etoile Nord |",
        ],
        (4, 2, 1),
    ),
    (
        [
            "## Environnement : staging",
            "L’alias « Étoile Nord » désigne le service svc-star.",
        ],
        (2, None, 1),
    ),
]:
    result = rank(case(src))
    assert result["status"] == "suggestions"
    (item,) = result["suggestions"]
    bridge = item["bridge"]
    assert (
        bridge["alias_line"],
        bridge["header_line"],
        bridge["environment_line"],
    ) == expected
    assert item["contract_id"] == "C-staging" and item["runbook"]["alias"] == dict(
        side="after", line=1, revision="rb-new"
    )
typed = ["alias=Etoile Nord | service_id=svc-star | environment=staging"]
for item in (
    case(typed + ["alias=Étoile Nord | service_id=svc-other | environment=staging"]),
    case(typed, current=False),
    case(["## Staging", typed[0].replace("staging", "production")]),
    case(["Le compte rendu cite Étoile Nord et svc-star."]),
    case([]),
):
    assert rank(item)["status"] == "needs_review"
old = case(typed)
old["catalog"].append(
    dict(
        source_id="cat-old",
        revision="obsolete",
        current=False,
        lines=["alias=Etoile Nord | service_id=svc-other | environment=staging"],
    )
)
assert rank(old)["suggestions"][0]["bridge"]["revision"] == "cat-rev"
assert (
    rank(case(typed, ["Nota", "Clause", "Nota"], ["Nota", "Nota", "Clause"]))["status"]
    == "move_only"
)
(item,) = rank(case(typed, after=["## Étoile Nord"]))["suggestions"]
assert item["runbook"]["before_line"] == 2 and item["runbook"]["after_line"] is None
print("development smoke passed")

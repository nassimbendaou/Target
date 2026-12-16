# Synthetic bilingual prose comparator

A literal baseline, not a model or a general prose interpreter. Inputs are
trusted local JSON: `criteria` contains unique `{service, metric}` pairs,
and `sources` contains unique `{source_id, revision, text, normative, current}`.
The flags are fixture assertions; `revision` is the lowercase SHA-256 digest of
the entire UTF-8 source. Neither authorship nor source independence is proved.

An eligible source must be one full, unqualified sentence (with at most one
final LF), for example:

- `For service catalog, metric p95 must be < 450 ms for 45 seconds.`
- `Pour le service catalog, la métrique p95 doit être < 450 ms pendant 45 secondes.`

The fixed grammar accepts explicit comparison operators, `ms`, `s`,
`%`, `MiB`, positive seconds/minutes and dot/comma decimal literals.
Identifiers match exactly; minutes normalize to seconds, but threshold units
are not converted. Negation, qualifiers, conjunctions and unsupported wording
are not interpreted: their eligible source IDs enter `review_sources` and
prevent proposed/missing conclusions for any pair. Explicitly parsed sentences
on unrequested service/metric pairs cannot be borrowed. Non-current or
non-normative sources are excluded.

The JSON output is `{criteria, review_sources}`. Each criterion contains
`{service, metric, status, alternatives}`. Statuses are `proposed`, `missing`,
`needs_review` and `conflicting`. Alternatives keep structured operator,
decimal string, threshold unit, duration in seconds, and all exact references.
Each reference includes source ID, revision and UTF-8 byte half-open spans
with literal text for each field. Independent source IDs that assert different
values, operators, units or durations produce a conflict rather than a winner.
A proposal is not approval; absence only describes these fixture inputs.
Malformed envelopes and digest mismatches exit nonzero without a result.

From the repository root:

```sh
python experiments/prose_criteria/comparator.py experiments/prose_criteria/example.json
python -m unittest discover -s experiments/prose_criteria -q
```

These are development examples, not held-out accuracy measurements. No Target
runtime changes, dependencies, network, connectors, model calls, or actions.

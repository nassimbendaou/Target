# Blind multi-field extraction: do not activate

One cold model run on 24 independent synthetic French and English tickets,
covering 32 requested service/metric pairs and 168 expected evidence-field
spans. The model received the frozen prompt and unlabelled source records.
The independently owned labels were used only for scoring. Source metadata
and revisions were supplied fixture inputs, not inferred permissions.

| Metric | Strict prose comparator | Saved model run |
|---|---:|---:|
| Exact pairs | 12/32 | 27/32 |
| Exact explicit pairs | 2/16 | 13/16 (81.25%) |
| Exact field spans | 56/168 | 165/168 |
| Invented normalized alternatives | 0 | 0 |
| Malformed outputs | 0 | 0 |
| Wrong field spans | 0 | 3 |

The model fails the frozen zero-unsupported-span gate. Its explicit-pair
accuracy was also below the earlier 90% target used for #40; that is a
comparison, not a separately registered numerical threshold for #43. It cited digits belonging to another
value and an `s` inside a word. Those bytes exist in the source, but they
do not establish the corresponding typed value or unit. In two other
pairs, it returned `missing` rather than the expected `needs_review`
for ambiguous evidence. Better aggregate accuracy than the strict
comparator does not justify activation. An extraction is a draft,
not evidence of an approval or a verdict on real service health.

A future experiment could require each typed field span to be a complete
token, linked to the qualifying source sentence and to the asserted
service/metric. Do not repair or tune using this now-disclosed benchmark.
Require fresh blinded data; this result says nothing about real tickets,
runtime reliability or production readiness.

## Reproduce scoring only

Run from the repository root with Python 3 and the original comparator
bytes; they match benchmark commit
`b763d2bf9a57bcd4cd79cfc28a2461c340bf2ce9` and master snapshot
`013a991c0402825806434c519a0e493530d20dea`. The held-out records, prompt,
saved model answers and printed score files are unmodified. The originals
`score.py` and `baseline.py` are carried byte-for-byte as `*.py.txt`
snapshots to preserve the reviewed scripts without reformatting.

```sh
set -eu
D=experiments/prose_criteria/evaluation
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
sha256sum -c "$D/SHA256SUMS"
python3 "$D/baseline.py.txt" experiments/prose_criteria "$D/input.json" > "$work/baseline.json"
python3 "$D/score.py.txt" "$D/input.json" "$D/labels.json" "$work/baseline.json" > "$work/baseline-score.json"
python3 "$D/score.py.txt" "$D/input.json" "$D/labels.json" "$D/predictions.json" > "$work/model-score.json"
cmp "$work/baseline-score.json" "$D/baseline-score.json"
cmp "$work/model-score.json" "$D/model-score.json"
```

Raw prediction SHA-256:
`346a517325062f67144c50369bc5096a6a6c7402f14efbf5814a0ecc2585f1db`.
These commands never rerun model inference.

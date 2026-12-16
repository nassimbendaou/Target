# Synthetic latency criterion extraction: one blind run

On 40 independent synthetic French and English tickets, one cold GPT-6.1
Sol run received the frozen prompt and unlabelled source records. It checked
one criterion only: a latency limit with exact source evidence. The reviewer
owned the labels and scored the saved output separately. Sources include
supplied normative and current-revision flags; this experiment did not infer
those flags. Extraction creates a draft, not proof of approval or authority
to take any action.

| Metric | GPT-6.1 Sol |
|---|---:|
| Exact status, criterion and cited span | 38/40 |
| English / French | 19/20 each |
| Explicit proposals exact | 16/16 |
| False proposals | 0 |
| Extra or unsupported criteria | 0 |
| Unsupported references | 0 |
| Uninspectable outputs | 0 |

Both errors were false absences: the model returned `missing` rather than
`needs_review` for `en-19` and `fr-19`. The strict canonical baseline
returned `missing` for all 40, scored 8/40, and did not offer any
proposals. It is a useful check on the canonical grammar, not a competitive
language extraction comparison. This result is neither a timing comparison
nor evidence of readiness on real tickets, different criteria or sources
without trusted metadata. Do not activate; use a fresh blind set for any
next variant.

## Reproduce the scoring locally

From the repository root, use Python 3 and the original phase-one verifier
from commit `bad64471b1a976af964934341abe4f19ae805004`. No sending data
or calling models is required: the commands score the saved prediction
bytes. The frozen original `score.py` and `baseline.py` are carried
byte-for-byte as `*.py.txt` snapshots so repository formatting does not
rewrite the reviewed scripts.

```sh
D=experiments/criterion_verifier/evaluation
sha256sum -c "$D/SHA256SUMS"
python3 "$D/score.py.txt" "$D/input.json" "$D/labels.json" "$D/predictions.json"
python3 "$D/baseline.py.txt" experiments/criterion_verifier "$D/input.json" > /tmp/target-criterion-baseline.json
python3 "$D/score.py.txt" "$D/input.json" "$D/labels.json" /tmp/target-criterion-baseline.json
```

The first score matches `model-score.json`. The scorer only includes
`uninspectable_output` when it encounters one; absence here means zero.
The files are synthetic artifacts from this single run. This recipe
reproduces scoring, not a new inference result.

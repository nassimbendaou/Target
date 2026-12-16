# Review-trained CPU passage ranker: do not activate

The offline experiment learned a small pairwise residual on top of a frozen heuristic from 16 explicitly reviewed synthetic preferences across four domains. Passive clicks, out-of-pool preferences and duplicate pairs did not teach the model. The same training data reproduced the same artifact twice; six residual coefficients were nonzero. Training and evaluation used separate case, domain, template, source-family and entity groups, with an exact normalized-text overlap check. The learner only reorders the common, prefiltered #24 shortlist; it cannot admit a passage or change the shared no-candidate abstention rule.

| On 48 blind synthetic EN/FR cases | Each frozen baseline | Trained CPU head |
|---|---:|---:|
| Correct first on answerable cases | 12/36 | 24/36 |
| Paraphrase positives | 0/24 | 24/24 |
| Exact positives | 12/12 | 0/12 |
| False offers when distractors were admitted but no answer existed | 6/6 | 6/6 |
| Abstentions with no admitted candidates | 6/6 | 6/6 |
| Wrong-scope offers | 0 | 0 |

Baselines: BM25, fixed heuristic, its identical zero-weight ablation, pinned local mMARCO and the fixed 50/50 mMARCO/heuristic blend. Every baseline and the trained head used the same offered-candidate pool. The trained head improved aggregate top-1 by 12 cases, but failed both the exact-control and no-new-unsupported-offer conditions: it displaced every correct exact match. An admitted distractor can still produce a false offer, and the unchanged scope gate is not proof of safe abstention. **Do not activate or tune on this now-disclosed set.**

The training preferences were skewed: BM25 scored the preferred passage lower in 13 of 16 pairs, higher in two, and tied in one. The negative coefficients on lexical features are consistent with that skew. **Post hoc diagnostic (not a frozen baseline or gate):** selecting the last passage in the stock lexical shortlist, which on these cases contained exactly two passages or was empty, reproduced the trained output **48/48**, including **42/42** nonempty cases. It likewise got 24/24 paraphrases and 0/12 exact controls. This run cannot establish semantic learning beyond that reversal or identify a causal contribution of each feature. A new experiment needs independently reviewed, better-balanced preferences and genuinely fresh blind cases. These are counts from synthetic passages, not product accuracy or time savings. There is no live training, user data, upload, runtime change or deployment.

## Reproduce locally

From the repository root with Python 3 and the frozen artifacts. These checks, fitting, splitting and scoring do not call a model or require third-party packages:

```sh
set -eu
D=experiments/reviewed-cpu-ranker
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
sha256sum -c "$D/SHA256SUMS"
python3 "$D/ranker.py" train "$D/training.json" "$D/feedback.json" > "$work/artifact.json" 2> "$work/feedback-audit.json"
cmp "$work/artifact.json" "$D/artifact.json"
cmp "$work/feedback-audit.json" "$D/feedback-audit.json"
python3 "$D/ranker.py" split "$D/training.json" "$D/input.json" > "$work/split.json"
cmp "$work/split.json" "$D/split.json"
PYTHONPATH=. python3 "$D/score.py" "$D/input.json" "$D/labels.json" "$D/predictions.json" > "$work/results.json"
cmp "$work/results.json" "$D/results.json"
```

To regenerate predictions in that same shell, use the existing #24 CPU environment and the same already-staged local mMARCO checkpoint (`1427fd652930e4ba29e8149678df786c240d8825`), with networking disabled. `PINNED_CPU_PYTHON` is the interpreter path; `LOCAL_MMARCO_DIR` is the directory of verified local weights. Never fetch weights for this replay:

```sh
unshare --user --map-root-user --net "$PINNED_CPU_PYTHON" "$D/ranker.py" rank "$D/input.json" "$D/artifact.json" \
  --local-model-dir "$LOCAL_MMARCO_DIR" > "$work/predictions.json"
cmp "$work/predictions.json" "$D/predictions.json"
```

Use the original pinned environment for byte comparison. The manifest records exact bytes. No local checkpoint is needed to score the saved predictions.

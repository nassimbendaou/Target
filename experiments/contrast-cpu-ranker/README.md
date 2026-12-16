# CPU contrast test: stop before held-out ranking

This follows the inverse-lexical shortcut in [#62](https://github.com/nassimbendaou/Target/pull/62). It uses fresh, independently authored synthetic [contrast pairs](https://arxiv.org/abs/2004.02709): swap the requested relation without changing the two passages, their metadata, or the stock lexical order. The expected passage flips. Matched bags of words and lengths remove two shortcuts; they do not prove generalization. Each method would use the same normalized stock order, regardless of the raw input order. The 12 no-answer cases each still have two admissible distractors.

A five-cue, bounded CPU residual was fit on 16 separate reviewed training queries. Learned coefficients are nonnegative and capped at 0.12; the score contribution is capped at ±0.20 without altering the frozen lexical coefficients. A shuffled-label artifact is included. Abstention was calibrated only on four separate development cases. Threshold 1 passed those two positives without allowing either negative, which was a feasibility check, not a held-out result.

The frozen preflight, before evaluating any trained or mMARCO held-out predictions, yielded:

| Check | Result |
|---|---:|
| Twin pairs with unchanged stock BM25 order | 12/12 |
| Correct passages inside the common candidate shortlist | 24/24 |
| Positive queries allowed by the separate cue gate | 0/24 |
| Upper bound on complete pairs after gating | 0/12 |
| Mandatory offers on admitted no-answer controls | 0/12 |

The cue grammar recognized none of the held-out positive phrasing, so the common gate suppressed everything. The experiment cannot reach 22 correct positives or 10 complete pairs under its frozen protocol; we stopped before held-out ranking. Zero offers on negatives does **not** establish effective absence detection. This is a coverage failure, not a measured result for the trained head or incumbent ranker. Neither was evaluated on the held-out set. No tuning on this disclosed set, no device changes, and no integration, activation or deployment.

## Reproduce the stop

Run from the repository root with Python 3 (standard library only). No model artifact downloads or inference are needed. Temporary detailed preflight output need not be shared.

```sh
set -eu
D=experiments/contrast-cpu-ranker
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
sha256sum -c "$D/SHA256SUMS"
python3 "$D/hold63.py" "$work/input.json" "$work/labels.json"
cmp "$work/input.json" "$D/input.json"
cmp "$work/labels.json" "$D/labels.json"
(cd "$work"; python3 "$OLDPWD/$D/train_dev.py")
for f in training feedback calibration calibration-key; do cmp "$work/$f.json" "$D/$f.json"; done
python3 "$D/experiment.py" fit "$D/training.json" "$D/feedback.json" > "$work/artifact.json"
cmp "$work/artifact.json" "$D/artifact.json"
python3 "$D/experiment.py" calibrate "$D/calibration.json" "$D/calibration-key.json" > "$work/calibration-report.json"
cmp "$work/calibration-report.json" "$D/calibration-report.json"
python3 "$D/experiment.py" split "$D/training.json" "$D/input.json" > "$work/train-test-split.json"
python3 "$D/experiment.py" split "$D/calibration.json" "$D/input.json" > "$work/dev-test-split.json"
cmp "$work/train-test-split.json" "$D/train-test-split.json"
cmp "$work/dev-test-split.json" "$D/dev-test-split.json"
PYTHONPATH=".:$D" python3 -B "$D/preflight.py" experiments.contrast-cpu-ranker.experiment \
  "$D/input.json" "$D/labels.json" "$D/calibration-report.json" > "$work/preflight.json"
python3 - "$work/preflight.json" <<'PY'
import json, sys
from pathlib import Path
x = json.loads(Path(sys.argv[1]).read_text())
out = {k: v for k, v in x.items() if k not in ("rows", "pairs", "mandatory_negative_offer_ids")}
out.update(cases=len(x["rows"]), twins=len(x["pairs"]), mandatory_negative_offers=len(x["mandatory_negative_offer_ids"]))
print(json.dumps(out, sort_keys=True, indent=2))
PY
```

The last command prints the bundled `preflight-summary.json`. The ranking command is kept in the experimental runner but was not invoked on held-out data.

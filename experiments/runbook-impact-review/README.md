# Runbook change review ranking: synthetic blind trial

Given a before/after runbook and scoped contract candidates, suggest at most three contracts a person should review. Both methods get identical inputs and exact service, environment, current-revision and explicit-ID restrictions. The comparator detects moved lines via multisets and ranks remaining candidates with scoped BM25. Suggestions cite exact changed runbook lines and contract revisions; they are not approvals, decisions, or a verdict of real service health. This is inspired by the [documentation-to-code traceability study](https://arxiv.org/abs/2506.16440), not a direct replication.

| On 20 synthetic cases (10 French, 10 English) | Scoped BM25 | Saved model run |
|---|---:|---:|
| Relevant contracts cited in the top three (micro recall) | 11/15 | 15/15 |
| Total suggestions | 27 | 15 |
| Unknown cases sent to review without suggestions | 1/4 | 4/4 |
| Cosmetic cases with suggestions | 0/3 | 0/3 |
| Wrong-scope/revision suggestions or fabricated anchors | 0 | 0 |
| Definitive no-impact claims on critical changes | 0 | 0 |

Gain **+26.67 percentage points**; the frozen 15-point, grounding and non-regression gates pass on this set. This is one cold trial with an OpenAI GPT-6.1 Sol worker in fresh context: only the frozen prompt and input were supplied, not the answer key. The harness and worker shared a computer; this was context and dispatch isolation, not an operating-system isolation guarantee. The model chose each status, contract and line index; a serializer copied the corresponding exact source text and revision strings without changing those decisions. This measures selection and source binding, not verbatim copying ability. These authored synthetic fixtures are not real runbooks. The scope gate checks only supplied fields, not source authenticity, real infrastructure, or authorization. The result is not production precision, operator time saved, or approval to activate a model. A subsequent experiment needs fresh blind data.

## Reproduce scoring (Python 3 standard library)

```sh
set -eu
D=experiments/runbook-impact-review
sha256sum -c "$D/SHA256SUMS"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
python3 "$D/evaluate.py" "$D/input.json" "$D/labels.json" > "$work/baseline.json"
python3 "$D/evaluate.py" "$D/input.json" "$D/labels.json" "$D/predictions.json" > "$work/results.json"
cmp "$work/baseline.json" "$D/baseline.json"
cmp "$work/results.json" "$D/results.json"
```

The manifest pins the generator, inputs, prompt, labels, evaluator, saved predictions and score files. Scoring makes no model calls and requires no network. Input SHA-256 `84f77034ad35ec03dbbf003f1e9655e1355a0245f4797a747c3563d902a1d080`; saved predictions SHA-256 `6b8879d067ab1612b7f5754ea698ce683607a722c43f9100c7200284f17baff2`; score SHA-256 `0183d16b6598b3c88581c3221899ff0de1e45f3725a0c87546e97d4450e97941`.

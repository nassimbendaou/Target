# Catalog bridge benchmark: stop at the deterministic result

Can an offline comparator connect a changed runbook to a contract through a separately versioned service catalog? A suggestion must cite the changed runbook, the explicit alias-to-service binding and the correct contract revision, within the supplied environment. At most three suggestions; a missing or ambiguous link goes to review. This is advisory only. The multi-hop design was inspired by [MuSiQue](https://arxiv.org/abs/2108.00573).

An independently authored and frozen key covers 60 synthetic cases, 12 per family. Both deterministic comparators see the same inputs. Typed-only lookup uses typed mappings and literal alias matching. The scoped comparator adds normalized aliases, note and section-scoped table parsing, and uses the same lexical contract ranking. A case is exact only when the complete set of independently permitted chains and their source references matches. Correct abstention is a success on missing-bridge controls, not a positive chain hit. The scorer depends on the completeness of the exact source alternatives recorded in the key; it does not infer extra equivalent evidence.

| Exact cases | Typed-only lookup | Scoped deterministic parser |
|---|---:|---:|
| Narrative bridge | 0/12 | 0/12 |
| Section-scoped table bridge | 0/12 | 12/12 |
| Typed positive controls | 12/12 | 12/12 |
| Paired reassignment controls | 0/12 | 12/12 |
| Correct missing-bridge abstentions | 12/12 | 12/12 |
| **All cases** | **24/60** | **48/60** |
| **Positive cases with exact chains** | **12/48** | **36/48** |

The frozen gate required an assisted method to score at least 10/12 and improve by at least 2 cases over the strongest deterministic comparator **in each** semi-structured family. Tables were already 12/12, so that gate was unattainable on this set and **no assisted model was run**. Thus this result says nothing about model performance on narrative bridges. The scoped comparator's fixed narrative patterns did not match this sample. The 120 catalog and 240 contract documents are supplied input counts over 60 cases, not what an agent actually opened, runtime measurements, or time saved. This synthetic trial is not operator or production evidence and enables nothing at runtime.

## Reproduce scoring locally

From the repository root with Python 3 (standard library only):

```sh
set -eu
D=experiments/catalog-bridge-review
sha256sum -c "$D/SHA256SUMS"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
python3 "$D/dev_smoke.py"
python3 "$D/hold59.py" "$work/input.json" "$work/labels.json"
cmp "$work/input.json" "$D/input.json"
cmp "$work/labels.json" "$D/labels.json"
python3 "$D/baseline.py" "$D/input.json" --typed-only > "$work/exact.json"
python3 "$D/baseline.py" "$D/input.json" > "$work/credible.json"
cmp "$work/exact.json" "$D/exact.json"
cmp "$work/credible.json" "$D/credible.json"
python3 "$D/score.py" "$D/input.json" "$D/labels.json" \
  --exact "$D/exact.json" --credible "$D/credible.json" > "$work/results.json"
cmp "$work/results.json" "$D/results.json"
```

This reproduces the inputs, scoring key, both comparator outputs, and report locally. There are no model calls or live infrastructure.

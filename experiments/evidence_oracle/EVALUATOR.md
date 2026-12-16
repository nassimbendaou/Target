# Offline occurrence-evidence evaluator

This is a deterministic check for the synthetic policy in [the frozen oracle](README.md).
It does not run Ansible, contact a monitor or use a model. A successful job is not
proof that a post-change check ran or that a service is healthy.

Give the CLI one input dossier, not an outer fixture row or its expected result:

```sh
python -m experiments.evidence_oracle.evaluator --explain < dossier.json
python -m unittest discover -s tests -p test_evidence_evaluator.py
```

Without `--explain`, the result is only `verdict`, `reason` and sorted `refs`.
With it, `defects` groups every failed admissibility check on rejected
observations. Off-scope or stale decoys are not reasons to discount an otherwise
admissible observation. If nothing is admissible, the first defect in policy
order is the primary reason. If there are multiple admissible observations and
they contain both a pass and a fail, the verdict is `conflict`, with all
admissible references. Invalid dossiers produce no verdict.

Primary defect order: change, target, version, or control mismatch; measurement
not after the change; measurement after receipt; receipt after review; then
expired. The evaluator takes the declared times and ids as inputs. It cannot
establish who collected an observation, whether the source is trustworthy, or
whether a different observation exists elsewhere.

## Checks for this experiment

- **Public regression, not held out:** 73/73 existing oracle cases matched
  exactly. The public case test compares the frozen outcomes in a separate
  caller; the evaluator does not read the fixtures or key.
- **Separate synthetic challenge:** 23/24 exact against the independently
  frozen answer key, zero false verifications and unchanged results when
  observation order was reversed. All eight malformed dossiers were rejected.
- **Independent adjudication:** in the lone discrepancy, the original key
  recorded `indeterminate` although a pass and a fail were both admissible
  and the reason and references were correct. The existing public contract
  uses `conflict` for that reason. The evaluator and the raw key were not
  changed. The raw score remains 23/24, or 24/24 against the independently
  adjudicated policy. This is not an operator study or a model-accuracy result.

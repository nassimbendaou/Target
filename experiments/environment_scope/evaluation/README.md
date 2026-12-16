# Controlled environment declaration trial

An independent reviewer generated 17 canonical synthetic French/English
inputs and 17 paired decoys. The original typed anchor gate (#48) ignores
the separate environment declaration. The wrapper (#55) checks that the
request and the independently supplied declaration use the same permitted
environment and that the declaration refers to the same source and revision.
It then calls that unchanged typed anchor gate.

| Controlled inputs | Original gate consistent | Wrapper consistent | Wrapper needs review |
|---|---:|---:|---:|
| Canonical inputs | 17/17 | 17/17 | 0/17 |
| Paired decoys | 13/17 | 0/17 | 17/17 |

Decoys include missing, null, malformed or conflicting environment
declarations, wrong source/revision, wrong request service or metric, and
ineligible sources. The original gate already stopped the last four
service/metric and eligibility controls; the wrapper did not change it.
These are constructed records and paired mutations, not observed error
rates, an authentication check, a test of authorization, a verification
of actual environment, or a measurement of model accuracy. The environment
label and source eligibility are caller-supplied fixture assertions.
This trial does not justify runtime activation.

## Reproduce locally

The frozen reviewer harness is preserved byte-for-byte as `trial.py.txt`
(SHA-256 in the manifest), tested against original wrapper commit
`a3dd09da6d966852244706ae412ec99e076538ed`. The small baseline adapter
reuses its fixture constructor and mutation list, calls the original gate
without the fourth (environment declaration) argument, and compares
statuses without changing the original harness.

From the repository root with Python 3:

```sh
set -eu
D=experiments/environment_scope/evaluation
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
sha256sum -c "$D/SHA256SUMS"
python3 "$D/trial.py.txt" . > "$work/wrapper-results.jsonl"
python3 "$D/compare_baseline.py" > "$work/baseline-counts.json"
cmp "$work/wrapper-results.jsonl" "$D/wrapper-results.jsonl"
cmp "$work/baseline-counts.json" "$D/baseline-counts.json"
```

No real sources, model call, network, or Target runtime is involved.

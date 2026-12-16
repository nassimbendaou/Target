# Controlled bilingual trial: typed span roles

A separate reviewer constructed 36 synthetic English/French records to
compare exact UTF-8 byte validation with the frozen typed anchor gate.
The stronger gate checks that written spans belong to the requested fields
in its narrowly recognized sentence, not merely that the selected bytes
exist. This was a controlled mutation trial, not a model run or a repeat
of the #43 held-out benchmark.

| Constructed inputs | Byte check accepted | Typed gate consistent | Typed gate needs review |
|---|---:|---:|---:|
| Canonical valid | 12/12 | 12/12 | 0/12 |
| Valid natural prose outside the grammar | 4/4 | 0/4 | 4/4 |
| Wrong-role spans | 16/16 | 0/16 | 16/16 |
| Separate invalid controls | 2/4 | 0/4 | 4/4 |

The wrong-role mutations used the other field's threshold or duration unit,
or digits from another value or from inside a number. The separate controls
were a stale source, a non-normative source, an incomplete span shape and an
offset inside a UTF-8 character. The byte check alone accepted the two
source-eligibility controls; typed validation sent all four for review.

In this constructed mix, typed validation removed all 16 wrong-role false
acceptances, but accepted only 12/16 valid cases versus 16/16 for the byte
check. The four remaining valid cases were sent to review, not declared
wrong. These are counts on deliberately selected synthetic cases, not
estimated production error rates, LLM performance or general prose support.
The flags for freshness and eligibility are assumptions in these records.

Keep this gate offline. A useful next test would be an explicitly invited,
human-reviewed advisory draft on a fresh dataset: reviewers see each
highlighted field, can correct or discard it, and no suggestion launches or
approves anything. This experiment does not justify runtime activation.

## Reproduce the controlled trial

Run from the repository root with Python 3. The manifest pins the exact
gate bytes from approved commit `9d7ceb6d6b31a75f6d8d81c3836dea4ceda0f277`.
The original trial script is preserved byte-for-byte as `trial.py.txt`
rather than reformatted. The two saved JSON artifacts are unmodified.

```sh
set -eu
D=experiments/typed_anchors/evaluation
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
sha256sum -c "$D/SHA256SUMS"
python3 "$D/trial.py.txt" experiments/typed_anchors "$work/evidence.json" > "$work/counts.json"
cmp "$work/counts.json" "$D/counts.json"
cmp "$work/evidence.json" "$D/evidence.json"
```

No model, network, production source, or Target runtime is involved.

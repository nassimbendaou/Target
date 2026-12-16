# Structured criterion verifier (synthetic experiment)

A deterministic verifier for structured candidates, not an extractor or an approval mechanism. It supports tiny trusted JSON fixtures only: source identifiers are unique, a revision is the lowercase SHA-256 digest of the complete UTF-8 source, and fixture metadata marks the normative, current source. Those flags and independence by source ID are fixture assumptions, not facts proved by the verifier.

A candidate identifies a criterion and source revision and supplies a half-open UTF-8 byte span plus its literal. Integrity checking works on arbitrary UTF-8 lines; the proposal policy is intentionally much narrower. Only entire synthetic sources containing a single canonical record like `requirement latency: <= 10 ms` in the matching criterion context (with at most one final LF) can propose structured thresholds. A canonical-looking line inside a longer source is never enough, even when its byte span is exact. A natural-language line not matching the grammar goes to review. The experiment neither recognizes general negation nor infers scope from prose. Distinct supported thresholds from separate sources are reported as conflicting with every exact reference, not resolved. Units are not converted or treated as semantically equivalent. No complete source search is inferred from a missing candidate.

Run from repository root: `python -m unittest discover -s experiments/criterion_verifier -q`. These developer fixtures are not a held-out evaluation. No runtime, external provider, data ingestion, credentials, or execution.

Try the local JSON fixture:

```sh
python experiments/criterion_verifier/verifier.py experiments/criterion_verifier/example.json
```

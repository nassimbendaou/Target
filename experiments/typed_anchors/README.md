# Synthetic typed-anchor gate

Byte validation checks the source ID, exact SHA-256 revision and each half-open
UTF-8 byte fragment. That cannot tell whether a matching number or unit is the
threshold, the observation duration, or merely a substring. The typed gate
requires the originally supplied spans to be the exact full tokens in their
expected roles in **one complete EN or FR sentence**. It does not look for a
convenient alternate span, reorder candidates, or propose a correction.

Inputs are `record` (source ID, revision, text, trusted normative/current
flags), `candidate` (same identity and revision plus the seven
`{start, end, literal}` anchors), and exact expected `scope` (service and
metric). Examples of the deliberately closed grammar:

- On invoices, settlement must stay <= 5 s throughout a window of 5 s.
- Sur invoices, settlement doit rester <= 8,25 s durant une fenêtre de 4 min.

The output is `consistent` only for exact role-aligned anchors, otherwise
`needs_review` with a categorical reason and, for role mismatch, the
affected field names. “Consistent” is not an approval, validity judgment
about a business requirement, or extraction accuracy claim. Context outside
the single sentence, mixed clauses, negation, qualified scope, and prose
with more than one candidate threshold do not qualify. There is no conversion
or comparison between units. Flags and source identifiers are trusted
synthetic inputs, and the digest is a consistency check, not signing.

Run the paired byte-only / typed-gate developer scenarios with:

```sh
python -m unittest discover -s experiments/typed_anchors -q
```

The same anchors in the negative developer fixtures can pass byte validation
while failing the typed gate, including swapped repeated tokens and partial
number spans. These are not held-out results. There are no model calls,
dependencies, connectors, runtime changes or actions.

# Evidence passage abstention (offline, synthetic)

Unchanged experimental BM25 picks the top exact-scope source (scope, date and
entity) if one exists, even when the score is zero. The policy compares that same
leader and offers it only when at least one normalized non-stopword query token
matches and at least 50% of distinct non-stopword query tokens match. No external
model, data download, runtime change, or verification verdict.

## Freeze protocol

Development uses 16 synthetic cases across French/English (8 answerable, 8
not answerable; among the latter, 6 have eligible distractors). Grid: minimum
token matches 1/2/3 and overlap 0.25/0.50/0.75. Require at least 7/8 strict
answerable top-1 on dev; minimize no-answer offers, then choose the least
restrictive thresholds among ties. This selects 1 token / 0.50 overlap.
Commit thresholds, preprocessing, ranker and dev set before receiving independent
held-out cases. Do not select or refit a policy on the held-out results.

An answerable case has at least one eligible judged relevant ref, even when it
contradicts the proposition in the query. Strict top-1 counts abstentions as
misses. False offers are offers on cases with no relevant ref; report all and
the subset with eligible distractors. Coverage, offered precision and any
out-of-scope offers are separate. Report EN/FR denominators independently.
A high-overlap distractor may pass, and a valid paraphrase may be suppressed.
Neither a passage nor abstention proves or disproves a claim.

Run `python3 experiments/evidence_abstention/abstention_benchmark.py [fixture.json]`.
Run `python3 -m unittest discover -s experiments/evidence_abstention -v`.

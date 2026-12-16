# Blind result: do not activate overlap abstention

On 12 independent synthetic questions, the frozen filter did not reduce
irrelevant suggestions on questions with no relevant passage. It removed
the baseline's only correct first suggestion. The filter abstained more
often, but only on questions that had a relevant passage.

| Metric | Always-offer BM25 | BM25 with frozen abstention |
|---|---:|---:|
| False offers on no-answer questions (all had eligible distractors) | 6/6 | 6/6 |
| Strict top-1 on answerable questions | 1/6 | 0/6 |
| Offers on answerable questions | 6/6 | 2/6 |
| Correct first among answerable offers | 1/6 | 0/2 |
| Overall offers | 12/12 | 8/12 |
| Out-of-scope offers | 0 | 0 |

For each language separately (three answerable and three no-answer),
false offers were 3/3 with both policies and offers on answerable questions
fell from 3/3 to 1/3. English strict top-1 went from 1/3 to 0/3;
French stayed at 0/3.

These are deliberately challenging synthetic examples, not estimates of
production performance. All no-answer cases contain eligible distractors.
Zero out-of-scope offers tests the separate metadata gate on this suite;
it does not establish relevance. Neither policy validates a claim.

## Reproduce

The reviewer-authored file was already on disk at 2026-12-16 11:12:08
UTC+01:00 (recorded file modification time). The policy and dev set were
frozen at 2026-12-16 11:12:19 UTC+01:00, commit
`69cc8f90ca85408887ac98cfa669fb727a2f279f`; the file was withheld from the
policy author until that freeze. No policy or dev inputs changed after
release of blind results.

```sh
sha256sum experiments/evidence_abstention/{dev,policy,holdout}.json
python3 experiments/evidence_abstention/abstention_benchmark.py experiments/evidence_abstention/holdout.json
python3 -m unittest discover -s experiments/evidence_abstention -v
```

- Dev SHA-256: `cb29d8d3053380d28c3789269f5f9b175dc1391900b4699f85ff4f71ed5ef87a`
- Policy SHA-256: `8b6c6edda8e8f06679e3b5269ccb46543dca0e89b6dcefc45cbf086b4962d7dc`
- Holdout SHA-256: `8b990f87d02444660f9371058b64cbff3105181442cbe9034484eec9bd07b519`

Keep this experiment offline; do not activate or retune this filter on these
cases. This set is now public diagnostic data, not a future blind test.
A new variant needs genuinely fresh reviewer-blinded cases.

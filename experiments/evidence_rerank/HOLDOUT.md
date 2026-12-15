# Synthetic bilingual ranking holdout

Independent locked evaluation data, not training or tuning data. Do not select
an encoder, similarity threshold, matching policy, prompt, or candidate
strategy by inspecting these labels. Freeze those choices before scoring.
If the results inform a change, report the scores as historical development
results and use another independent holdout for the next performance claim.

The 24 case pools are synthetic and contain no real tickets or receipts.
Each claim language contributes four exact/collision positives, four
paraphrase positives, two cases without any metadata-eligible passage,
and two with eligible but non-evidentiary passages. Some matches are
cross-lingual. In positive cases, one gold passage answers the question,
three same-scope/date/entity passages do not, and three verbatim evidence
collisions disagree with exactly one strict metadata field (scope, date, or
entity). Version conflicts are represented in passage text within the same
partition: the wrong version does not answer a version-specific question.

`relevant_refs` records exact evidence references, not lexical matches.
`no-eligible-sources` should return no candidate after strict metadata
filtering. `eligible-but-irrelevant` is different: ranking alone may still
suggest a candidate, but it does not prove the claim; report that behavior
separately instead of counting those references as good evidence. Report
metrics separately by language and category. This small, constructed
fixture does not establish accuracy on real operational data.

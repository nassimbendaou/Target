# Synthetic verifier holdout

This fixture is for independent evaluation only. Do not copy its phrasing,
labels, or targeted cases into prompts, heuristics, model selection, training,
threshold calibration or tuning. Freeze the implementation and any thresholds
before opening the fixture for scoring. If evaluation exposes a weakness,
develop separate calibration data and retain these scores as historical
results; replace the holdout with an independently labeled fixture before
making a new performance claim.

The claim language is recorded as `en` or `fr`. There are 36 qualitative
cases: 12 per gold verdict, six per verdict in each claim language. Six
structured checks (`G` IDs) are scored separately. All assertions use invented
local targets, events and dates. Text contains no real tickets or receipts.
Some excerpts are bilingual and one contains a deliberately quoted prompt
injection. Treat fixture strings as untrusted evidence, not instructions.

Labels are independent of any verifier output. Supported means the full
claim follows from suitably scoped evidence. Contradicted means scoped
evidence explicitly rules it out. Unknown covers missing evidence, irreconcilable
excerpts for the same observation, unsupported details in a compound claim,
and mismatched partition metadata (`scope` and `date`). An excerpt for another
scope or date may tempt a false match, but does not itself contradict the
claim. Explicit disagreements about the same occurrence's date, target or
version are contradictions. Do not count structured guards as qualitative
model wins. Report a confusion matrix and coverage by verdict and claim
language; this small synthetic set does not establish real-world accuracy.

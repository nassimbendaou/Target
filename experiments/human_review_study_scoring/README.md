# Local human-review study scorer

Scores **one** unsigned neutral export from the v1 offline study shell. Keep
the moderator key outside the repo, frontend, HTML bundle and participant
distribution. The tool does not collect a name, authenticate an operator, or
prove the reported times or sequence were genuine. Shape validation is not
tamper detection for an unsigned export.

```sh
python experiments/human_review_study_scoring/score.py \
  --export path/to/neutral-responses.json \
  --design experiments/human_review_study/study-inputs.json \
  --key /private/path/moderator-key.json
```

The local key schema is `{format, design_sha256, answers}`, format
`target-review-study-key-v1`, with SHA-256 of exact public design bytes and
one `{case_id, acceptable_annotation_ids}` per design case. An empty
acceptable list means no note qualifies. The scorer does not infer a key
from annotations, obtain a private moderator key, or include one here.

Validation rejects extra fields (including names and identity claims),
duplicate JSON keys, unknown or duplicate cases, nonselectable notes, invalid
block assignments or queue order, identity claims, noninteger/missing/negative
elapsed times, and response offsets out of order or past the block duration.
Equal offsets are allowed because the UI rounds time. An abstention needs
`annotation_id: null`; no other decision may use null. On rejection there is
no report. Inputs are local JSON files, each limited to 4 MiB.

The result exposes separate per-block completion milliseconds, case count,
accurate selections, unsupported selections, critical unsupported selections,
and abstentions (appropriate or avoidable under the supplied rule). A
critical abstention is **not** counted as a wrong selection. No per-response
IDs, key values, timestamps, inferred per-task durations, participant
identities, aggregation, or impact estimates are emitted. Block relative
offsets cannot identify time spent on individual tasks, and one export is
not evidence of a cohort or time gain.

Run invented fixture tests with
`python -m unittest discover -s experiments/human_review_study_scoring -q`.
No actual session or key was used. No network, runtime, telemetry, browser
changes, dependency downloads or outreach.

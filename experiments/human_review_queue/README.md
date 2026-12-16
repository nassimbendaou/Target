# Human review queue (offline prototype)

Open `index.html` as a local file in a modern browser. No build, server,
dependency installation, credentials, or network is needed. The HTML is the
standalone build. It uses four invented cases with no live data.

The highest-priority field is asked first, one at a time. An existing human
annotation is selectable only when its source matches the field's declared
source. AI samples and wrong-source notes remain context only. Manual entries
are labeled drafts, not evidence. Skipped and unvisited fields stay unresolved.
Changing cases starts a new blank draft. The export is unsigned JSON, not an
audit record, approval, decision, or persistent application state.

No operator A/B, time saving, or real annotation accuracy has been measured.

Run fixture and export invariants from the repository root:

```sh
node --test experiments/human_review_queue/queue.test.mjs
```

## Optional preference draft

Open **Compare two excerpts** to review six bundled, invented comparisons. It
does not change the original queue or its unsigned draft. Select a comparison,
choose an excerpt (or equivalent, neither, or unsure), choose a reason, then
explicitly download the draft. Swapping the excerpts preserves your selected
evidence and produces the same file for the same choice. Changing the comparison
clears the choice and reason.

The separate `target.preference-draft.v1` file is synthetic, unsigned, and
`training_eligible: false`. It contains no question or excerpt text, operator
metadata, presentation order, or click history. Non-winning decisions designate
no preferred or rejected evidence. This demo neither imports preferences nor
passes them to an experiment or model. No data leaves the page unless you
download the file; the download stays on your device.

Test both draft paths:

```sh
node --test experiments/human_review_queue/*.test.mjs
```

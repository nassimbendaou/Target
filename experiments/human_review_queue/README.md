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

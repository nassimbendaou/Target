# Human review study shell · offline

Build with Node and a frozen public input fixture (not the scoring key):
```sh
node experiments/human_review_study/build.mjs path/to/public-inputs.json /tmp/target-review-study.html
```
Open the HTML directly. No server, network, or dependencies. The build only
includes presentation fields. Do not distribute any scoring key with it.

Both layouts display the same field context, source labels and human-note
options. The queue visits critical fields first and shows one at a time; the
flat control shows all fields in a block. Layout is visible, but the screen
does not name the arms or expose correctness feedback. Leave unresolved is a
response. Any human note can be selected as an unsigned study choice, not
proof or approval. AI samples cannot be selected. No performance is measured
by this prototype's automated checks, and no people were tested.

An item's elapsed time is its response timestamp relative to block start,
not active reading time. The export separately includes block durations.
The optional JSON is generated locally after both blocks, contains no
participant identity or condition labels, and is never sent automatically.
Use the neutral sequence ID and ordinal block number to recover assignments
from the separate public protocol. Nothing is persisted
in browser storage; refresh or close to discard.

Frozen public v2 input: `study-inputs.json`, SHA-256
`7212b2960b7371d96493daf645dd7e22db25bff35d320072690cad34cd944382`.
Pass this file as the first argument in the command above. The first proposed
fixture freeze was lost during workspace recovery and is not part of this study.

# Target Control Room

Target is a local Ansible console. It should help an operator pick an approved playbook, recognize the state of a run, and get to its evidence without guessing.

- Use graphite for active controls and output, warm paper for records, and signal lime for the launch action and the selected destination. A status always has a text label. IDs, counts, and output use the system monospace; read everything else in the system sans.
- The Target aperture on the execution desk echoes the mark. It is not a map, chart, or live reading. Keep it out of the way of the launcher. Separate sections with space or one rule rather than nested boxes.
- Jobs opens with the launcher and run history. The inspector follows the selected run. Triage describes recorded evidence; Compare shows two persisted runs, not a guessed diagnosis. Do not invent counts or use zero to stand in for unavailable data.
- On phones, use the labelled bottom dock and one-column evidence. Reserve room for the dock, including the safe-area inset. Make primary controls and run rows at least 44 CSS pixels high. On larger screens, keep the desktop rail and split Jobs list/inspector.
- Separate a loading, empty, filtered-empty, and failed load. Keep the last known history visible on refresh failure and say what went wrong. Keyboard focus must stay visible; opening a run must lead to the relevant evidence.

Review with the [anti-slop rubric](https://github.com/miqdadbadjuber/anti-slop) as a filter, not a style pack. Check the real browser at 320, 390, tablet, and desktop widths with actual job data plus labelled test fixtures for error paths. Run contrast and keyboard checks; automated scans do not replace device and assistive-technology testing.

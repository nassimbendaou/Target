# Held-out result: useful signal, not safe to confirm claims

On 42 independently labeled synthetic cases, rules alone gave **18/42**
correct verdicts. The same rules plus gated MiniLMv2 gave **22/42**, but also
produced **two false confirmations and one false contradiction**. Do not use
this model to confirm Target claims automatically. A human-review aid would
still need separate evaluation before use on real evidence.

| Sample           | Method    | Correct | Supported | Contradicted | Unknown | False confirmations | False contradictions |
| ---------------- | --------- | ------: | --------: | -----------: | ------: | ------------------: | -------------------: |
| All (42)         | Rules     |   18/42 |         2 |            2 |      38 |                   0 |                    0 |
| All (42)         | Gated NLI |   22/42 |         7 |            5 |      30 |                   2 |                    1 |
| Qualitative (36) | Rules     |   12/36 |         0 |            0 |      36 |                   0 |                    0 |
| Qualitative (36) | Gated NLI |   16/36 |         5 |            3 |      28 |                   2 |                    1 |
| Structured (6)   | Either    |     6/6 |         2 |            2 |       2 |                   0 |                    0 |

“Correct” includes correct unknowns. Across the 24 qualitative claims with
decisive gold labels, rules abstained on all 24; gated NLI abstained on 17.
Of the model's eight decisive qualitative predictions, five were correct and
three were wrong. Two of its five qualitative confirmations were false. The
structured guards were identical across both runs and never invoked NLI.

## Qualitative confusion matrix

Rows are expected verdicts. Columns are predictions, in the order
**supported / contradicted / unknown**. Rules predicted unknown on every
qualitative case (12 each by gold verdict).

| Expected     | All 36 | EN claim (18) | FR claim (18) |
| ------------ | ------ | ------------- | ------------- |
| Supported    | 3/0/9  | 0/0/6         | 3/0/3         |
| Contradicted | 2/2/8  | 1/2/3         | 1/0/5         |
| Unknown      | 0/1/11 | 0/0/6         | 0/1/5         |

For each claim language, rules gave 6/18 correct and gated NLI gave 8/18.
Yet the failure modes differed: this sample has no correct English support
prediction and no correct French contradiction prediction. The small sample
cannot establish equal performance across languages.

- **Q16**, explicit version disagreement: expected contradiction, predicted support.
- **Q19**, negation: expected contradiction, predicted support.
- **Q35**, version context not established: expected unknown, predicted contradiction.

## Provenance and reproducibility

- Protocol and code froze at `eeb59ef0fb8e8181e8bef4f27885ca18acc06f30` before scoring.
- The [independent holdout](HOLDOUT.md) was authored at `eb05efd90e8c0fc6629e054b97834780c2fa88d6`. The unmodified JSON SHA-256 is
  `7eef0c8ab140ec2ee9fd0cf9a232c53bc81b41c6550a0f1283fcd951d23d2802`.
- Actual weights: `MoritzLaurer/multilingual-MiniLMv2-L6-mnli-xnli` at revision
  `0a71e92a985b6e1ad1828cf67ce9c459639c1dca`. Python 3.12.16,
  PyTorch 2.10.0+cpu, Transformers 4.57.6, Safetensors 0.7.0,
  Tokenizers 0.22.2, two CPU threads.
- The CLI ran under a fresh Linux network namespace without external access.
  Two gated runs produced byte-identical JSON. In one cold process the CLI
  took **6.494 s**, including artifact checks, model loading and 35 real
  premise–hypothesis calls. The standalone rules CLI took **0.056 s**. These
  are individual wall-clock observations, not a latency or throughput study.
- No thresholds, code rules, or fixture labels were changed in response to
  the scores. No production service, user data, connector or hosted inference
  was used. This is not a real-log accuracy benchmark.

Keep deterministic status/count guards and explicit unknowns. If revisiting
qualitative assistance, use separate development data for any improvement and
score it on a fresh independent holdout. Do not convert this result into a
production verification or execution feature.

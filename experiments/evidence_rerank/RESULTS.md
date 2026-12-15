# Held-out result: better source order, not an evidence verdict

On 24 synthetic queries, including 16 with a relevant source, the local
reranker improved **MRR@3 from 0.6458 to 0.8438** and moved the relevant
source to rank one on **11/16 instead of 7/16**. It received exactly the same
filtered BM25 candidate set. The gain came from paraphrases, not from cases
where the query and evidence already matched lexically.

| Positive subset     | Method   | Hit at 1 | Hit at 3 | Recall@3 |  MRR@3 |
| ------------------- | -------- | -------: | -------: | -------: | -----: |
| All (16)            | BM25     |     7/16 |    15/16 |    93.8% | 0.6458 |
| All (16)            | Reranker |    11/16 |    16/16 |     100% | 0.8438 |
| EN queries (8)      | BM25     |      3/8 |      8/8 |     100% | 0.6250 |
| EN queries (8)      | Reranker |      4/8 |      8/8 |     100% | 0.7500 |
| FR queries (8)      | BM25     |      4/8 |      7/8 |    87.5% | 0.6667 |
| FR queries (8)      | Reranker |      7/8 |      8/8 |     100% | 0.9375 |
| Exact/collision (8) | BM25     |      7/8 |      8/8 |     100% | 0.9375 |
| Exact/collision (8) | Reranker |      7/8 |      8/8 |     100% | 0.9375 |
| Paraphrase (8)      | BM25     |      0/8 |      7/8 |    87.5% | 0.3542 |
| Paraphrase (8)      | Reranker |      4/8 |      8/8 |     100% | 0.7500 |

Each positive case has one judged relevant source, so hit at 3 expressed as
a percentage equals recall@3 here. BM25 candidate recall@5 was 16/16 for
both paths: this holdout has only four eligible passages per positive case
and cannot validate retrieval at scale. A separate development test verifies
that an eligible source below the pool cutoff cannot be recovered.

Per-query results were not uniformly better: one exact-match case (R05)
dropped from rank one to two, while another (R03) improved in the opposite
direction. Differences between EN and FR on eight positives each do not
establish a language-performance gap.

## Negative cases and fallback

- Both methods returned **zero references** in all four cases with no
  metadata-eligible candidate. The model was never called in those cases.
- Across all 24 cases, **no out-of-scope/date/entity source** appeared in the
  candidate pool or in either ranked result.
- Both methods still suggested in-scope passages in **4/4 cases that had
  eligible passages but no relevant evidence**. Ranking is not semantic
  abstention and never establishes that evidence exists. These cases are
  reported separately, not counted as recall successes.
- Optional loader and inference failure paths retained deterministic BM25
  output, flagged reranking unavailable, and published no partial model scores
  (verified by development tests and the independent QA run).

## Timing and provenance

- Exact base: `f0ab07dcede5e56acb9a8b762417b42e85a168eb`. The ranking code,
  checkpoint and parameters froze at `098bda0d8f405c6fb958ad1d424850a7ab53ef34`
  before scoring.
- The [independent holdout](HOLDOUT.md) was authored at
  `2c941ef7e44c772f6033764bcae2b6dbddc51a0d`. Its unchanged JSON SHA-256 is
  `65e017e46d649304b248e2505fa3208a69687dd92e4b0c02903ae094eb55f15f`.
- Model: mMARCO multilingual MiniLMv2 L12 at pinned revision
  `1427fd652930e4ba29e8149678df786c240d8825`. Python 3.12.16,
  PyTorch 2.10.0+cpu, Transformers 4.57.6, Safetensors 0.7.0,
  Tokenizers 0.22.2, two CPU threads.
- Two full evaluations in Linux network namespaces emitted byte-identical
  JSON. One cold invocation took **0.043 s for BM25** and **7.344 s for
  reranking**, including verification, imports, loading, and 76 scored pairs.
  In a separate instrumented process, model setup took 4.366 s and evaluation
  1.183 s after loading; scoring batches took median 56.1 ms across 20 queries
  (38.4–76.0 ms range). These are local observations, not a latency SLA.

**Conclusion:** for a future human-inspected search tool, this is a promising
reranker on synthetic paraphrases. Keep lexical fallback and hard metadata
filters; do not promote the rankings to evidence validation or connect them
to job execution. Test a new independent, larger and noisier corpus first.
No Target runtime, real evidence or hosted inference was used.

# Offline evidence retrieval and reranking experiment

This uses only an independent, bundled **synthetic** EN/FR holdout. It compares
the same evidence candidate set ordered by lexical BM25 or a multilingual
cross-encoder. Neither path verifies a claim, makes a recommendation to act,
or is integrated with Target's runtime, UI, jobs, APIs or storage. See the
[independent holdout](HOLDOUT.md) and [measured results](RESULTS.md).

## Frozen protocol

1. Require exact **scope, canonical ISO date and entity** equality against
   synthetic metadata. Ineligible passages do not contribute to lexical
   statistics and never reach the model. If none qualify, return an empty list.
2. Unicode NFKC + casefold, split alphanumeric tokens, score scoped documents
   with BM25 (`k1=1.2`, `b=0.75`) and unique query terms. Break score ties by
   stable reference (including zero-score passages, to allow cross-language
   trials). Freeze the first five candidates. The lexical result is the first
   three references.
3. When available, the pinned local cross-encoder receives only those same
   candidates. Rank its relevance logits descending; ties keep BM25 order.
   Show at most three stable references. Reranking cannot recover a source
   omitted from the five-candidate pool. A relevance logit is not a verdict,
   a probability of correctness or a safe threshold for an action.
4. Report MRR@3 (zero for a positive query if no relevant source appears),
   hit counts at 1 and 3, mean recall@3 and candidate recall@5. Denominators
   include queries with at least one independently judged relevant source.
   Separately report empty results for metadata-filtered cases and count any
   in-scope suggestions with no relevant gold reference. This second case is
   **not** semantic abstention; it can include irrelevant suggestions.
5. Application eligibility never depends on model scores. On model load,
   tokenizer-length or inference error, return BM25 with explicit unavailable
   status. Never present partial reranking as measured. No threshold, ranking
   settings, checkpoint or holdout labels are adjusted after scoring.

## Run locally

```sh
python -m unittest discover -s experiments/evidence_rerank
python experiments/evidence_rerank/benchmark.py
```

The BM25 path uses only Python's standard library. The optional reranker may
reuse the disposable ML environment described in the
[separate NLI experiment](../evidence_nli/README.md). No packages are added to
the application. One-time public artifact provisioning, separate from inference:

```sh
umask 077
mkdir -p .data/evidence-rerank-model
revision=1427fd652930e4ba29e8149678df786c240d8825
base="https://huggingface.co/cross-encoder/mmarco-mMiniLMv2-L12-H384-v1/resolve/$revision"
for artifact in config.json tokenizer.json model.safetensors; do
  curl -fLS "$base/$artifact" -o ".data/evidence-rerank-model/$artifact" || exit 1
done
```

The pinned [mMARCO model repository](https://huggingface.co/cross-encoder/mmarco-mMiniLMv2-L12-H384-v1/tree/1427fd652930e4ba29e8149678df786c240d8825)
publishes the multilingual L12 MiniLMv2 reranker under Apache-2.0. The optional
loader checks all three SHA-256 values before ML imports, rejects extra files
and symlinks, uses Safetensors only, configures Hugging Face offline mode, and
loads the known built-in CPU architecture without remote code. A pair exceeding
512 tokens makes the reranker fail closed to BM25 rather than truncating.
After provisioning, an offline evaluation (with optional Linux net isolation):

```sh
unshare --user --map-root-user --net python experiments/evidence_rerank/benchmark.py \
  --model-dir .data/evidence-rerank-model
```

The only input corpus is the bundled fixture. Output contains references,
auditable candidate sets, and derived metrics, not the request or passage
text. An unavailable optional model exits 2 with explicit BM25-only output.
No real receipts, logs, network inference or external connectors are involved.

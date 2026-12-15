# Evidence checker: offline Target experiment

This benchmark answers one narrow question: does a small local bilingual
natural-language inference (NLI) classifier add reliable qualitative evidence
judgments beyond deterministic rules? It handles **only the bundled, synthetic
EN/FR fixture**. It is not a Target integration, monitor, verifier of real job
logs, production permission boundary, or trigger for any action.

## Protocol frozen before the held-out fixture

1. Require an exact synthetic scope label and canonical calendar date; compare
   only evidence with the same scope, date and kind. Never let model output
   override those comparisons. Do not recover missing or differently scoped
   evidence from the text.
2. Handle structured status and integer count deterministically. Matching typed
   values support the claim, different values contradict it. Invalid or
   conflicting matching records abstain. A sentence about a number is not a
   substitute for a structured count.
3. For eligible qualitative evidence, the rules-only baseline always returns
   unknown. The optional model scores each scoped snippet as **premise**, claim
   as **hypothesis**; entailment supports, contradiction contradicts. A label
   requires top probability ≥0.90 with ≥0.20 margin. Neutral or any input
   exceeding 256 model tokens abstains rather than truncating. All matching
   snippets must agree on one decisive label, otherwise return unknown. This
   deliberately favors abstention over guessing.
4. Benchmark without fitting the model, adjusting thresholds, or editing the
   independent fixture after inspecting scores. False confirmations are
   predictions of support when gold was contradiction **or** unknown; false
   contradictions are their symmetric counterpart. Unknown is reported
   separately, as is abstention where the gold verdict was decisive. Report all
   rows and separate structured from qualitative results.

Scope labels are synthetic fixture metadata, not trusted host names or an
authorization mechanism. This cannot validate the source or authenticity of
real evidence. Quoted instruction-like strings are just input text to the
classifier; there is no generative agent or tool access. High model
probabilities are neither calibrated safety guarantees nor verified facts.

## Reproduce

From the repository root:

```sh
python -m unittest discover -s experiments/evidence_nli
python experiments/evidence_nli/benchmark.py
```

This rules-only run uses the standard library and reports NLI as **not run**,
never as a success or a second rules result. The [holdout](HOLDOUT.md) was
authored separately and copied unchanged. See [measured results](RESULTS.md).

Optional one-time provisioning. This step downloads **only** public package
wheels and pinned model artifacts; it never sends fixture text or makes an
inference request. Use a disposable environment, outside the application:

```sh
umask 077
python3.12 -m venv .data/evidence-nli-venv
. .data/evidence-nli-venv/bin/activate
python -m pip install --only-binary=:all: --index-url https://download.pytorch.org/whl/cpu 'torch==2.10.0+cpu'
python -m pip install --only-binary=:all: --index-url https://pypi.org/simple 'transformers==4.57.6' 'safetensors==0.7.0'
mkdir -p .data/evidence-nli-model
revision=0a71e92a985b6e1ad1828cf67ce9c459639c1dca
base="https://huggingface.co/MoritzLaurer/multilingual-MiniLMv2-L6-mnli-xnli/resolve/$revision"
for artifact in config.json tokenizer.json model.safetensors; do
  curl -fLS "$base/$artifact" -o ".data/evidence-nli-model/$artifact" || exit 1
done
```

The pinned [model repository](https://huggingface.co/MoritzLaurer/multilingual-MiniLMv2-L6-mnli-xnli/tree/0a71e92a985b6e1ad1828cf67ce9c459639c1dca)
publishes the multilingual MiniLMv2 MNLI/XNLI classifier under MIT. This uses
its 428 MB Safetensors checkpoint, not a pickle or remotely supplied code.
The loader requires exactly the three regular files and verifies every SHA-256
before importing the optional ML libraries. Weights and packages are not
committed or added to Target's runtime.

When the files are local, disconnect the network for inference if desired:

```sh
python experiments/evidence_nli/benchmark.py --model-dir .data/evidence-nli-model
```

Inference uses CPU, Hugging Face offline mode, local-only loading, and the
known built-in sequence-classification architecture. A missing or mismatched
model makes this command exit 2 with explicit unavailability and rules-only
results; it does not pretend to run NLI. An inference error also discards
partial model predictions. The benchmark JSON excludes wall-clock timing.

The JSON output includes the fixture SHA-256, the pinned model revision,
per-case verdicts and reasons, and aggregate counts. A small synthetic suite
can expose failure modes but cannot establish production readiness, safe
on-call automation, performance on real logs or parity across languages.

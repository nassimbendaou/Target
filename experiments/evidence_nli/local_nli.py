"""The only optional adapter: pinned files and an offline CPU classifier, never a service."""

import hashlib
import math
import os

MODEL = "MoritzLaurer/multilingual-MiniLMv2-L6-mnli-xnli"
REVISION = "0a71e92a985b6e1ad1828cf67ce9c459639c1dca"
ARTIFACTS = {
    "config.json": "79862295be1538a947e0f56d495ef8d658c3eaebcfb42c7ad96229d195ca745d",
    "tokenizer.json": "098c131bb4423163db239755e309facaa6850059f850f9f3d88a78344a4b631c",
    "model.safetensors": "91b323ccf247ec1e3b5925d566230bae7c52de8147e6062b42e250089a3fc80b",
}
LABELS = ("entailment", "neutral", "contradiction")
MIN_CONFIDENCE = 0.90
MIN_MARGIN = 0.20
MAX_TOKENS = 256


def verify_artifacts(directory):
    if (
        not directory.is_dir()
        or {entry.name for entry in directory.iterdir()} != ARTIFACTS.keys()
    ):
        raise ValueError(
            "Local model directory must contain exactly the three pinned files"
        )
    for filename, expected in ARTIFACTS.items():
        path = directory / filename
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"Expected a regular local artifact: {filename}")
        with path.open("rb") as stream:
            observed = hashlib.file_digest(stream, "sha256").hexdigest()
        if observed != expected:
            raise ValueError(f"Pinned artifact hash mismatch: {filename}")


def verdict(scores):
    if len(scores) != len(LABELS) or not all(
        math.isfinite(n) and 0 <= n <= 1 for n in scores
    ):
        return "unknown"
    first, second, _ = sorted(range(3), key=scores.__getitem__, reverse=True)
    if scores[first] < MIN_CONFIDENCE or scores[first] - scores[second] < MIN_MARGIN:
        return "unknown"
    return ("supported", "unknown", "contradicted")[first]


class LocalNLI:
    def __init__(self, directory):
        verify_artifacts(directory)
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["TRANSFORMERS_OFFLINE"] = "1"
        os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
        os.environ["TOKENIZERS_PARALLELISM"] = "false"

        import torch
        from tokenizers import Tokenizer
        from transformers import XLMRobertaConfig, XLMRobertaForSequenceClassification

        self.torch = torch
        torch.set_num_threads(2)
        config = XLMRobertaConfig.from_json_file(directory / "config.json")
        if tuple(config.id2label.get(index) for index in range(3)) != LABELS:
            raise ValueError("Unexpected NLI label mapping")
        self.tokenizer = Tokenizer.from_file(str(directory / "tokenizer.json"))
        self.tokenizer.no_truncation()
        self.tokenizer.no_padding()
        self.model = (
            XLMRobertaForSequenceClassification.from_pretrained(
                directory,
                config=config,
                local_files_only=True,
                use_safetensors=True,
                trust_remote_code=False,
            )
            .to("cpu")
            .eval()
        )
        self.pairs = 0

    def __call__(self, premise, hypothesis):
        pair = self.tokenizer.encode(premise, hypothesis)
        if len(pair.ids) > MAX_TOKENS:
            return "unknown"
        with self.torch.inference_mode():
            result = self.model(
                input_ids=self.torch.tensor([pair.ids], device="cpu"),
                attention_mask=self.torch.tensor([pair.attention_mask], device="cpu"),
            )
            scores = result.logits.softmax(-1)[0].tolist()
        self.pairs += 1
        return verdict(scores)

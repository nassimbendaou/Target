"""One fixed multilingual relevance model, loaded from verified local files."""

import hashlib
import os

MODEL = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"
REVISION = "1427fd652930e4ba29e8149678df786c240d8825"
ARTIFACTS = {
    "config.json": "cc2cfe51aa3fd759d21d21acf5dfd6994aa67a3c9210636d22e143699d336c77",
    "tokenizer.json": "62c24cdc13d4c9952d63718d6c9fa4c287974249e16b7ade6d5a85e7bbb75626",
    "model.safetensors": "5daeca2481a76b5976a2bdc32f0a78532b6716da4f8cd3ff59460ef8d2f359b4",
}
MAX_TOKENS = 512


def verify_artifacts(directory):
    if (
        not directory.is_dir()
        or {entry.name for entry in directory.iterdir()} != ARTIFACTS.keys()
    ):
        raise ValueError(
            "Local model directory must contain exactly the three pinned artifacts"
        )
    for filename, expected in ARTIFACTS.items():
        path = directory / filename
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"Expected a regular local artifact: {filename}")
        with path.open("rb") as stream:
            observed = hashlib.file_digest(stream, "sha256").hexdigest()
        if observed != expected:
            raise ValueError(f"Pinned artifact hash mismatch: {filename}")


class LocalReranker:
    def __init__(self, directory):
        verify_artifacts(directory)
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["TRANSFORMERS_OFFLINE"] = "1"
        os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
        os.environ["TOKENIZERS_PARALLELISM"] = "false"

        import torch
        from tokenizers import Tokenizer
        from transformers import XLMRobertaConfig, XLMRobertaForSequenceClassification

        config = XLMRobertaConfig.from_json_file(directory / "config.json")
        if config.num_labels != 1 or config.pad_token_id != 1:
            raise ValueError("Unexpected reranker output or padding configuration")
        self.torch = torch
        torch.set_num_threads(2)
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

    def __call__(self, query, passages):
        if not passages:
            return []
        pairs = self.tokenizer.encode_batch([(query, text) for text in passages])
        width = max(len(pair.ids) for pair in pairs)
        if width > MAX_TOKENS:
            raise ValueError(
                "A query/passage pair exceeds the bound; no silent truncation"
            )
        ids = [pair.ids + [1] * (width - len(pair.ids)) for pair in pairs]
        masks = [pair.attention_mask + [0] * (width - len(pair.ids)) for pair in pairs]
        with self.torch.inference_mode():
            result = self.model(
                input_ids=self.torch.tensor(ids, device="cpu"),
                attention_mask=self.torch.tensor(masks, device="cpu"),
            )
            scores = result.logits[:, 0].tolist()
        self.pairs += len(pairs)
        return scores

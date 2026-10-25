"""Pinned multilingual ONNX models. Only explicit preparation downloads weights."""

import hashlib
from pathlib import Path
from threading import RLock

import numpy as np

from agent.bank_search.corpus import CorpusError

MODEL_SPECS = {
    "embedding": {
        "repo": "intfloat/multilingual-e5-small",
        "revision": "614241f622f53c4eeff9890bdc4f31cfecc418b3",
        "file": "onnx/model_qint8_avx512_vnni.onnx",
    },
    "reranker": {
        "repo": "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1",
        "revision": "1427fd652930e4ba29e8149678df786c240d8825",
        "file": "onnx/model_quint8_avx2.onnx",
    },
}
MODEL_FILES = ("config.json", "tokenizer.json", "tokenizer_config.json", "special_tokens_map.json")
_REGISTER_LOCK = RLock()


def download_models(root: Path) -> None:
    from huggingface_hub import snapshot_download

    for name, spec in MODEL_SPECS.items():
        snapshot_download(
            repo_id=spec["repo"],
            revision=spec["revision"],
            local_dir=root / name,
            allow_patterns=[spec["file"], *MODEL_FILES],
        )


def model_checksums(root: Path) -> dict[str, str]:
    hashes = {}
    for name, spec in MODEL_SPECS.items():
        for filename in (spec["file"], *MODEL_FILES):
            path = root / name / filename
            if not path.is_file():
                raise CorpusError("Модели поиска не подготовлены. Выполните prepare_bank_search.")
            digest = hashlib.sha256()
            with path.open("rb") as handle:
                for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                    digest.update(chunk)
            hashes[f"{name}/{filename}"] = digest.hexdigest()
    return hashes


class LocalModels:
    signature = MODEL_SPECS

    def __init__(self, root: Path):
        import onnxruntime
        from fastembed import TextEmbedding
        from fastembed.common.model_description import ModelSource, PoolingType
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        onnxruntime.disable_telemetry_events()
        # specific_model_path and local_files_only prohibit request-time downloads.
        options = {"threads": 2, "local_files_only": True, "providers": ["CPUExecutionProvider"]}
        with _REGISTER_LOCK:
            if not any(
                m["model"] == MODEL_SPECS["embedding"]["repo"]
                for m in TextEmbedding.list_supported_models()
            ):
                TextEmbedding.add_custom_model(
                    model=MODEL_SPECS["embedding"]["repo"],
                    pooling=PoolingType.MEAN,
                    normalization=True,
                    sources=ModelSource(hf=MODEL_SPECS["embedding"]["repo"]),
                    dim=384,
                    model_file=MODEL_SPECS["embedding"]["file"],
                )
            if not any(
                m["model"] == MODEL_SPECS["reranker"]["repo"]
                for m in TextCrossEncoder.list_supported_models()
            ):
                TextCrossEncoder.add_custom_model(
                    model=MODEL_SPECS["reranker"]["repo"],
                    sources=ModelSource(hf=MODEL_SPECS["reranker"]["repo"]),
                    model_file=MODEL_SPECS["reranker"]["file"],
                )
        self.encoder = TextEmbedding(
            model_name=MODEL_SPECS["embedding"]["repo"],
            specific_model_path=str(root / "embedding"),
            **options,
        )
        self.reranker = TextCrossEncoder(
            model_name=MODEL_SPECS["reranker"]["repo"],
            specific_model_path=str(root / "reranker"),
            **options,
        )
        self.lock = RLock()

    def embed(self, texts: list[str], *, query: bool = False) -> np.ndarray:
        prefix = "query: " if query else "passage: "
        with self.lock:
            return np.asarray(
                list(self.encoder.embed([prefix + t for t in texts], batch_size=16)),
                dtype=np.float32,
            )

    def rerank(self, pairs: list[tuple[str, str]]) -> np.ndarray:
        with self.lock:
            return np.asarray(list(self.reranker.rerank_pairs(pairs, batch_size=16)))

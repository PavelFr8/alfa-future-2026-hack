"""Offline model lifecycle, prefixes and weight identity without network access."""

import hashlib

import numpy as np
import pytest

from agent.bank_search.corpus import CorpusError
from agent.bank_search.models import MODEL_FILES, MODEL_SPECS, LocalModels, model_checksums


def test_weight_checksums_cover_tokenizers_and_require_all_files(tmp_path):
    with pytest.raises(CorpusError):
        model_checksums(tmp_path)
    for name, spec in MODEL_SPECS.items():
        for filename in (spec["file"], *MODEL_FILES):
            path = tmp_path / name / filename
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"model snapshot")
    hashes = model_checksums(tmp_path)
    assert len(hashes) == 10
    assert all(v == hashlib.sha256(b"model snapshot").hexdigest() for v in hashes.values())
    (tmp_path / "embedding/tokenizer.json").write_bytes(b"changed tokenizer")
    assert model_checksums(tmp_path) != hashes


def test_models_never_download_during_inference_and_use_e5_prefixes(tmp_path, monkeypatch):
    import fastembed
    from fastembed.rerank import cross_encoder

    constructors, inputs, registrations = [], [], []

    class Encoder:
        @classmethod
        def list_supported_models(cls):
            return []

        @classmethod
        def add_custom_model(cls, **kwargs):
            registrations.append(kwargs)

        def __init__(self, **kwargs):
            constructors.append(kwargs)

        def embed(self, texts, **kwargs):
            inputs.append(texts)
            return np.ones((len(texts), 384), dtype=np.float32)

        def rerank_pairs(self, pairs, **kwargs):
            return [0.5] * len(pairs)

    monkeypatch.setattr(fastembed, "TextEmbedding", Encoder)
    monkeypatch.setattr(cross_encoder, "TextCrossEncoder", Encoder)
    models = LocalModels(tmp_path)
    assert models.embed(["Документ"]).shape == (1, 384)
    assert models.embed(["Новость"], query=True).shape == (1, 384)
    assert inputs == [["passage: Документ"], ["query: Новость"]]
    assert models.rerank([("новость", "раздел документа")]).tolist() == [0.5]
    assert len(registrations) == 2
    assert all(c["local_files_only"] is True for c in constructors)
    assert all(c["providers"] == ["CPUExecutionProvider"] for c in constructors)
    assert constructors[0]["specific_model_path"] == str(tmp_path / "embedding")


def test_only_explicit_preparation_downloads_pinned_revisions(tmp_path, monkeypatch):
    import huggingface_hub

    from agent.bank_search.models import download_models

    calls = []
    monkeypatch.setattr(huggingface_hub, "snapshot_download", lambda **kw: calls.append(kw))
    download_models(tmp_path)
    assert len(calls) == 2
    for call, (name, spec) in zip(calls, MODEL_SPECS.items(), strict=True):
        assert call["revision"] == spec["revision"]
        assert call["local_dir"] == tmp_path / name
        assert call["allow_patterns"] == [spec["file"], *MODEL_FILES]

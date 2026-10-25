"""A small immutable corpus, BM25, dense vectors and batched cross-encoder ranking."""

import json
import os
from datetime import date
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Protocol

import numpy as np

from agent.bank_search.corpus import CorpusError, chunks_for
from agent.bank_search.ranking import BM25, fuse

VERSION = 2
CANDIDATES = 8
RESULTS = 3


class Models(Protocol):
    signature: dict

    def embed(self, texts: list[str], *, query: bool = False) -> np.ndarray: ...

    def rerank(self, pairs: list[tuple[str, str]]) -> np.ndarray: ...


def unit_vectors(values, rows: int) -> np.ndarray:
    array = np.asarray(values, dtype=np.float32)
    if array.ndim != 2 or len(array) != rows or not np.isfinite(array).all():
        raise CorpusError("Некорректная матрица векторов поиска.")
    norms = np.linalg.norm(array, axis=1, keepdims=True)
    if not (norms > 0).all():
        raise CorpusError("Нулевой вектор поиска.")
    return array / norms


def available(source: dict, as_of: date) -> bool:
    dates = [
        date.fromisoformat(source[key][:10])
        for key in ("published_at", "available_at")
        if source.get(key)
    ]
    return bool(dates) and max(dates) <= as_of and not source.get("archived", False)


class BankIndex:
    def __init__(self, metadata: dict, vectors: np.ndarray, models: Models):
        if metadata.get("version") != VERSION or metadata.get("models") != models.signature:
            raise CorpusError("Версия индекса или моделей изменилась; перестройте индекс.")
        self.metadata = metadata
        self.documents = {d["id"]: d for d in metadata["documents"]}
        self.chunks = metadata["chunks"]
        expected_chunks = [c for d in metadata["documents"] for c in chunks_for(d)]
        if self.chunks != expected_chunks:
            raise CorpusError("Фрагменты индекса не соответствуют исходным страницам.")
        if not self.chunks or len({c["id"] for c in self.chunks}) != len(self.chunks):
            raise CorpusError("Пустые или повторные фрагменты индекса.")
        self.vectors = unit_vectors(vectors, len(self.chunks))
        self.models = models
        self.texts = [
            self.documents[c["document_id"]]["source"]["title"] + "\n" + c["text"]
            for c in self.chunks
        ]
        self.bm25 = BM25(self.texts)

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        # Readers observe either complete generation, never a partially written index.
        # The file is closed before the rename: Windows cannot replace an open file.
        with NamedTemporaryFile(dir=path.parent, suffix=".npz", delete=False) as handle:
            temporary = Path(handle.name)
        try:
            with temporary.open("wb") as stream:
                np.savez_compressed(
                    stream,
                    metadata=json.dumps(self.metadata, ensure_ascii=False),
                    vectors=self.vectors,
                )
                stream.flush()
                os.fsync(stream.fileno())
            temporary.chmod(0o644)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)

    @classmethod
    def load(cls, path: Path, models: Models):
        try:
            with np.load(path, allow_pickle=False) as bundle:
                return cls(json.loads(str(bundle["metadata"])), bundle["vectors"], models)
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise CorpusError(
                "Не удалось прочитать индекс или версии моделей не совпадают."
            ) from error

    def source(self, chunk: dict) -> dict:
        document = self.documents[chunk["document_id"]]
        original = document["source"]
        return {
            **original,
            "source_id": chunk["id"],
            "document_id": document["id"],
            "page": chunk["page"],
            "text": chunk["context"],
            "url": f"/api/v1/bank-materials/{chunk['id']}/#page={chunk['page']}",
            "provenance": {
                **original["provenance"],
                "method": "full_document_ocr_with_targeted_visual_corrections",
                "transcript_sha256": document["transcript_sha256"],
                "page": chunk["page"],
                "scope": "Фрагмент полного постраничного OCR; ошибки распознавания возможны.",
            },
        }

    def search_batch(
        self,
        queries: list[str],
        *,
        as_of: date,
        min_score: float = -3.0,
        company_context: str = "",
    ) -> list[list[dict]]:
        if not queries:
            return []
        eligible = [
            i
            for i, c in enumerate(self.chunks)
            if available(self.documents[c["document_id"]]["source"], as_of)
        ]
        if not eligible:
            return [[] for _ in queries]
        query_vectors = unit_vectors(self.models.embed(queries, query=True), len(queries))
        if query_vectors.shape[1] != self.vectors.shape[1]:
            raise CorpusError("Размерности векторов запроса и индекса не совпадают.")
        dense_scores = query_vectors @ self.vectors.T
        company_scores = self.bm25.scores(company_context)
        company_max = max(company_scores, default=0) or 1
        groups, pairs = [], []
        for query, dense in zip(queries, dense_scores, strict=True):
            lexical = self.bm25.scores(query)
            lexical_top = sorted(
                (i for i in eligible if lexical[i] > 0), key=lambda i: (-lexical[i], i)
            )[:12]
            dense_top = sorted(eligible, key=lambda i: (-float(dense[i]), i))[:12]
            fused = fuse(lexical_top, dense_top, 24)
            # Near-duplicate passages must not crowd other relevant PDFs out of reranking.
            candidates, documents = [], set()
            for i in fused:
                document_id = self.chunks[i]["document_id"]
                if document_id not in documents:
                    candidates.append(i)
                    documents.add(document_id)
            candidates = (candidates + [i for i in fused if i not in candidates])[:CANDIDATES]
            groups.append(candidates)
            pairs.extend((query, self.texts[i]) for i in candidates)
        scores = np.asarray(self.models.rerank(pairs))
        if scores.shape != (len(pairs),) or not np.isfinite(scores).all():
            raise CorpusError("Некорректный ответ модели ранжирования.")
        results, offset = [], 0
        for query, group in zip(queries, groups, strict=True):
            lexical = self.bm25.scores(query)
            lexical_max = max((lexical[i] for i in eligible), default=0) or 1
            ranked = []
            for index, score in zip(group, scores[offset : offset + len(group)], strict=True):
                if float(score) < min_score:
                    continue
                chunk = self.chunks[index]
                source = self.documents[chunk["document_id"]]["source"]
                published = source.get("published_at") or source["available_at"]
                age = max(0, (as_of - date.fromisoformat(published[:10])).days)
                # Recency is a bounded tie-breaker, never a substitute for relevance.
                adjusted = (
                    float(score)
                    + 0.2 / (1 + age / 90)
                    + 0.25 * lexical[index] / lexical_max
                    + 0.1 * company_scores[index] / company_max
                )
                ranked.append((adjusted, index, float(score)))
            offset += len(group)
            ranked.sort(key=lambda row: (-row[0], row[1]))
            selected = []
            best_document = self.chunks[ranked[0][1]]["document_id"] if ranked else None
            for _, index, score in ranked:
                chunk = self.chunks[index]
                if chunk["document_id"] != best_document:
                    continue
                if any(
                    self.chunks[old]["page"] == chunk["page"]
                    and abs(self.chunks[old]["start"] - chunk["start"]) < 900
                    for old, _ in selected
                ):
                    continue
                selected.append((index, score))
                if len(selected) == RESULTS:
                    break
            results.append(
                [
                    {
                        **self.source(self.chunks[index]),
                        "retrieval": {"method": "bm25_dense_cross_encoder", "rerank_score": score},
                    }
                    for index, score in selected
                ]
            )
        return results


def build_index(documents: list[dict], models: Models) -> BankIndex:
    chunks = [chunk for document in documents for chunk in chunks_for(document)]
    metadata = {
        "version": VERSION,
        "models": models.signature,
        "documents": documents,
        "chunks": chunks,
    }
    by_id = {d["id"]: d for d in documents}
    texts = [by_id[c["document_id"]]["source"]["title"] + "\n" + c["text"] for c in chunks]
    return BankIndex(metadata, models.embed(texts), models)

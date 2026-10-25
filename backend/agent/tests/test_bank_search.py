"""Local retrieval must preserve page evidence and abstain on unrelated news."""

import hashlib
import json
from datetime import date

import numpy as np
import pytest

from agent.bank_search.corpus import CorpusError, read_documents
from agent.bank_search.index import BankIndex, build_index


class Models:
    """Controlled semantics; CI never downloads weights or calls an LLM."""

    signature = {"embedding": "test-v1", "reranker": "test-v1"}

    def embed(self, texts, *, query=False):
        return np.array(
            [[float("ставк" in t.lower()), float("золот" in t.lower()), 0.01] for t in texts],
            dtype=np.float32,
        )

    def rerank(self, pairs):
        return np.array(
            [4.0 if "ставк" in q.lower() and "ставк" in t.lower() else -8.0 for q, t in pairs]
        )


@pytest.fixture
def corpus(tmp_path):
    rows = []
    for name, published, text in (
        ("OLD", "2026-07-01", "Ожидаем снижения ключевой ставки. " * 80),
        ("NEW", "2026-09-11", "Ожидаем сохранения ключевой ставки. " * 80),
        ("GOLD", "2026-08-01", "Рынок золота и покупки центральных банков."),
    ):
        pdf = tmp_path / f"{name}.pdf"
        pdf.write_bytes(b"%PDF-1.4 test " + name.encode())
        (tmp_path / f"{name}.txt").write_text(f"--- Страница 1 из 1 ---\n\n{text}")
        rows.append(
            {
                "source_id": f"BANK_{name}_P1",
                "source_type": "bank_analytics",
                "source_name": "Альфа-Банк",
                "title": name,
                "published_at": published + "T00:00:00+00:00",
                "page_count": 1,
                "topics": ["ставк"] if name != "GOLD" else ["золот"],
                "provenance": {
                    "original_file": pdf.name,
                    "original_sha256": hashlib.sha256(pdf.read_bytes()).hexdigest(),
                },
            }
        )
    return tmp_path, rows


def test_full_pages_are_indexed_without_dropping_text(corpus):
    root, catalog = corpus
    documents = read_documents(root, catalog)
    assert len(documents) == 3
    first = documents[0]
    assert len(first["pages"][0]["text"]) > 2000
    index = build_index(documents, Models())
    chunks = [c for c in index.chunks if c["document_id"] == "BANK_OLD"]
    assert len(chunks) > 1
    assert chunks[0]["start"] == 0
    assert chunks[-1]["end"] == len(first["pages"][0]["text"])
    for previous, current in zip(chunks, chunks[1:], strict=False):
        assert current["start"] <= previous["end"]
    for chunk in chunks:
        assert chunk["text"] == first["pages"][0]["text"][chunk["start"] : chunk["end"]]


@pytest.mark.parametrize("problem", ["missing_page", "duplicate_page", "changed_pdf", "escape"])
def test_incomplete_or_unbound_corpus_is_rejected(corpus, problem):
    root, catalog = corpus
    if problem == "missing_page":
        catalog[0]["page_count"] = 2
    elif problem == "duplicate_page":
        path = root / "OLD.txt"
        path.write_text(path.read_text() + "\n--- Страница 1 из 1 ---\nПовтор")
    elif problem == "changed_pdf":
        (root / "OLD.pdf").write_bytes(b"different")
    else:
        catalog[0]["provenance"]["original_file"] = "../outside.pdf"
    with pytest.raises(CorpusError):
        read_documents(root, catalog)


def test_retrieval_returns_one_document_with_exact_page_context_and_citations(corpus):
    root, catalog = corpus
    index = build_index(read_documents(root, catalog), Models())
    results = index.search_batch(["ЦБ сохранил ключевую ставку"], as_of=date(2026, 10, 25))
    assert results[0]
    assert {r["document_id"] for r in results[0]} == {"BANK_NEW"}
    for row in results[0]:
        assert row["text"] in (root / "NEW.txt").read_text()
        assert row["page"] == 1
        assert row["retrieval"]["rerank_score"] == 4.0
        assert row["provenance"]["original_sha256"] == catalog[1]["provenance"]["original_sha256"]


def test_future_archived_and_unrelated_materials_do_not_become_evidence(corpus):
    root, catalog = corpus
    catalog[0]["archived"] = True
    index = build_index(read_documents(root, catalog), Models())
    results = index.search_batch(
        ["ЦБ сохранил ключевую ставку", "Результаты футбольного матча"],
        as_of=date(2026, 8, 15),
    )
    assert results == [[], []]


def test_index_roundtrip_validates_models_and_embedded_content(corpus, tmp_path):
    root, catalog = corpus
    index = build_index(read_documents(root, catalog), Models())
    path = tmp_path / "index.npz"
    index.save(path)
    restored = BankIndex.load(path, Models())
    assert restored.chunks == index.chunks
    assert np.allclose(restored.vectors, index.vectors)
    models = Models()
    models.signature = {"embedding": "other", "reranker": "test-v1"}
    with pytest.raises(CorpusError, match="модел"):
        BankIndex.load(path, models)
    # Metadata and vector row count must agree; no silent zip truncation.
    with path.open("wb") as handle:
        np.savez_compressed(handle, vectors=index.vectors[:1], metadata=json.dumps(index.metadata))
    with pytest.raises(CorpusError):
        BankIndex.load(path, Models())


def test_saved_index_rejects_nonfinite_vectors_and_scores(corpus):
    root, catalog = corpus
    models = Models()
    index = build_index(read_documents(root, catalog), models)
    models.rerank = lambda pairs: np.full(len(pairs), np.nan)
    with pytest.raises(CorpusError):
        index.search_batch(["ставка"], as_of=date(2026, 10, 25))


def test_changed_evidence_is_not_accepted_as_the_same_index(corpus):
    from copy import deepcopy

    root, catalog = corpus
    models = Models()
    index = build_index(read_documents(root, catalog), models)
    metadata = deepcopy(index.metadata)
    metadata["chunks"][0]["text"] = "Подменённая позиция банка"
    with pytest.raises(CorpusError):
        BankIndex(metadata, index.vectors, models)


def test_bm25_understands_russian_inflections_and_rare_terms():
    from agent.bank_search.ranking import BM25

    bm25 = BM25(["Ставка и стоимость кредитов", "Цена золота и покупки золотых ETF"])
    scores = bm25.scores("повышение ставки по кредитам")
    assert scores[0] > scores[1]
    assert bm25.scores("золотые ETF")[1] > bm25.scores("золотые ETF")[0]


def test_parallel_tokenization_does_not_mix_query_state(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from time import sleep

    from agent.bank_search import ranking

    class StatefulStemmer:
        # Snowball's Python stemmer mutates its word buffer and cursor.
        def stemWords(self, words):
            self.current = words
            sleep(0.005)
            return self.current

    monkeypatch.setattr(ranking, "_STEMMER", StatefulStemmer())
    queries = ["ставки", "золото", "инфляция", "кредиты"] * 8
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(ranking.tokens, queries))
    assert results == [[query] for query in queries]


@pytest.mark.parametrize("change", ["pages", "dates", "missing_document"])
def test_runtime_rejects_index_content_not_matching_originals(
    corpus, settings, monkeypatch, change
):
    from agent.bank_search import models, service
    from agent.bank_search.corpus import chunks_for

    root, catalog = corpus
    index = build_index(read_documents(root, catalog), Models())
    index.metadata.update(catalog_sha256=service.catalog_hash(catalog), model_files={})
    if change == "pages":
        index.metadata["documents"][0]["pages"][0]["text"] = "Подменённый прогноз банка."
    elif change == "dates":
        # Keep the authoritative registry intact while altering embedded metadata.
        from copy import deepcopy

        index.metadata = deepcopy(index.metadata)
        index.metadata["documents"][0]["source"]["published_at"] = "2020-01-01"
    else:
        index.metadata["documents"].pop()
    index.metadata["chunks"] = [c for d in index.metadata["documents"] for c in chunks_for(d)]
    index.vectors = np.ones((len(index.metadata["chunks"]), 3), dtype=np.float32)
    index.save(root / "index.npz")
    settings.BANK_SEARCH_DIR = settings.BANK_MATERIALS_DIR = root
    monkeypatch.setattr(service, "registry", lambda: catalog)
    monkeypatch.setattr(models, "LocalModels", lambda _: Models())
    monkeypatch.setattr(models, "model_checksums", lambda _: {})
    with pytest.raises(CorpusError):
        service.get_index()


def test_missing_index_is_explicit_and_does_not_fall_back_to_curated_excerpts(monkeypatch):
    from agent.bank_search import service

    def missing():
        raise FileNotFoundError("private-path")

    monkeypatch.setattr(service, "get_index", missing)
    result = service.retrieve_bank_context({}, [{"source_id": "a", "title": "Ставка ЦБ"}])
    assert result.sources == []
    assert result.diagnostics["status"] == "unavailable"
    assert result.limitations
    assert "private-path" not in str(result)


def test_event_batches_deduplicate_shared_sources_and_preserve_scope(corpus, monkeypatch):
    from agent.bank_search import service

    root, catalog = corpus
    index = build_index(read_documents(root, catalog), Models())
    monkeypatch.setattr(service, "get_index", lambda: index)
    news = [
        {"source_id": "a1", "cluster_id": "c1", "title": "Ставка ЦБ"},
        {"source_id": "a2", "cluster_id": "c1", "title": "Перепечатка решения ЦБ"},
        {"source_id": "a3", "cluster_id": "c2", "title": "Ставка ЦБ"},
        {"source_id": "a4", "cluster_id": "c3", "title": "Футбольный матч"},
    ]
    result = service.retrieve_bank_context({}, news, as_of=date(2026, 10, 25))
    assert result.diagnostics["queries"] == 3
    assert len(result.sources) == len({s["source_id"] for s in result.sources})
    assert all(s["retrieval_event_ids"] == ["c1", "c2"] for s in result.sources)
    assert service.sources_for_event(result.sources, [news[3]]) == []
    assert service.sources_for_event(result.sources, [news[0]]) == result.sources


def test_available_at_cannot_be_bypassed_by_an_earlier_published_date(corpus):
    root, catalog = corpus
    for row in catalog:
        row["available_at"] = "2026-10-24T00:00:00+00:00"
    index = build_index(read_documents(root, catalog), Models())
    assert index.search_batch(["ставка"], as_of=date(2026, 10, 23)) == [[]]


def test_opening_citation_does_not_load_models_and_keeps_pdf_version(corpus, monkeypatch):
    from agent.bank_search import service

    root, catalog = corpus
    index = build_index(read_documents(root, catalog), Models())
    monkeypatch.setattr(service, "registry", lambda: catalog)
    monkeypatch.setattr(service, "get_index", lambda: pytest.fail("PDF view loaded inference"))
    identifier = index.chunks[0]["id"]
    assert service.resolve_index_source(identifier)["provenance"] == catalog[0]["provenance"]
    assert service.resolve_index_source(identifier.rsplit("_V", 1)[0] + "_V00000000") is None
    assert service.resolve_index_source(identifier.replace("_P1_", "_P2_")) is None
    assert service.resolve_index_source("../../unknown") is None


def test_modified_transcript_invalidates_a_cached_generation(corpus, settings, monkeypatch):
    from agent.bank_search import models, service

    root, catalog = corpus
    index = build_index(read_documents(root, catalog), Models())
    index.metadata.update(catalog_sha256=service.catalog_hash(catalog), model_files={})
    index.save(root / "index.npz")
    settings.BANK_SEARCH_DIR = settings.BANK_MATERIALS_DIR = root
    monkeypatch.setattr(service, "registry", lambda: catalog)
    monkeypatch.setattr(models, "LocalModels", lambda _: Models())
    monkeypatch.setattr(models, "model_checksums", lambda _: {})
    first = service.get_index()
    assert service.get_index() is first
    path = root / "NEW.txt"
    path.write_text(path.read_text() + "\nИзменённый прогноз.")
    with pytest.raises(CorpusError, match="изменены"):
        service.get_index()


def test_news_experts_receive_only_their_events_bank_passages():
    from copy import deepcopy

    from agent.orchestrator import Orchestrator
    from agent.tests.test_expert_workflow import CARD, COMPANY, Tools
    from agent.tests.test_orchestrator import RESEARCH, SOURCE, FakeLLM

    source2 = {**SOURCE, "source_id": "a2", "cluster_id": "c2"}
    fact2 = deepcopy(RESEARCH["facts"][0])
    fact2.update(id="F2", evidence=[{"source_id": "a2", "quote": SOURCE["title"]}])
    llm = FakeLLM([CARD, {**CARD, "id": "I2", "fact_ids": ["F2"]}])
    runner = Orchestrator(llm, Tools(), expert_pipeline=True)
    state = {
        "company": COMPANY,
        "trace": [],
        "attempt": 0,
        "findings": [],
        "facts": RESEARCH["facts"] + [fact2],
        "sources": [SOURCE, source2],
        "bank_sources": [
            {"source_id": "BANK_A", "retrieval_event_ids": [SOURCE["cluster_id"]]},
            {"source_id": "BANK_B", "retrieval_event_ids": ["c2"]},
        ],
    }
    runner._expert_analyst(state)
    assert [s["source_id"] for s in llm.calls[0][1]["bank_sources"]] == ["BANK_A"]
    assert [s["source_id"] for s in llm.calls[1][1]["bank_sources"]] == ["BANK_B"]


def test_preparation_command_keeps_previous_index_on_incomplete_input(corpus, monkeypatch):
    from io import StringIO

    from django.core.management import call_command
    from django.core.management.base import CommandError

    from apps.analysis.management.commands import prepare_bank_search as command

    root, catalog = corpus
    monkeypatch.setattr(command, "registry", lambda: catalog)
    monkeypatch.setattr(command, "LocalModels", lambda _: Models())
    monkeypatch.setattr(command, "model_checksums", lambda _: {})
    monkeypatch.setattr(command, "download_models", lambda _: pytest.fail("Implicit download"))
    output, stdout = root / "prepared", StringIO()
    call_command("prepare_bank_search", materials=root, output=output, stdout=stdout)
    assert json.loads(stdout.getvalue())["pages"] == 3
    assert (output / "index.npz").stat().st_mode & 0o444 == 0o444
    before = (output / "index.npz").read_bytes()
    (root / "NEW.txt").write_text("Неполная расшифровка без страниц")
    with pytest.raises(CommandError):
        call_command("prepare_bank_search", materials=root, output=output, stdout=StringIO())
    assert (output / "index.npz").read_bytes() == before

"""Runtime retrieval: cached local index, one batch for all news, no downloads."""

import hashlib
import json
import logging
import re
from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache
from pathlib import Path
from threading import RLock
from time import perf_counter

from django.conf import settings

from agent.bank_search.corpus import CorpusError, read_documents
from agent.bank_search.registry import load_documents

logger = logging.getLogger(__name__)
_INDEX_LOCK = RLock()


@dataclass
class BankContext:
    sources: list[dict] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)
    diagnostics: dict = field(default_factory=dict)


def registry() -> list[dict]:
    # Preparation retains the archive; eligibility is evaluated at the report date.
    return load_documents(as_of=date.max, include_archived=True)


def catalog_hash(catalog: list[dict]) -> str:
    return hashlib.sha256(
        json.dumps(catalog, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


@lru_cache(maxsize=1)
def _load(root: str, materials: str, stamp: tuple, catalog_digest: str):
    import numpy as np

    from agent.bank_search.index import BankIndex
    from agent.bank_search.models import LocalModels, model_checksums

    # Validate both corpus identity and model weights once per immutable generation.
    index_root, material_root = Path(root), Path(materials)
    with np.load(index_root / "index.npz", allow_pickle=False) as bundle:
        metadata = json.loads(str(bundle["metadata"]))
        vectors = bundle["vectors"]
    if metadata.get("catalog_sha256") != catalog_digest:
        raise CorpusError("Каталог изменён; перестройте индекс аналитики.")
    # A stored checksum alone does not bind embedded pages/dates to the real files.
    # Reconstruct the corpus once per generation, including its complete document set.
    if metadata["documents"] != read_documents(material_root, registry()):
        raise CorpusError("Материалы или страницы индекса изменены; перестройте индекс аналитики.")
    if model_checksums(index_root / "models") != metadata.get("model_files"):
        raise CorpusError("Изменены файлы моделей; перестройте индекс аналитики.")
    return BankIndex(metadata, vectors, LocalModels(index_root / "models"))


def get_index():
    root, materials = Path(settings.BANK_SEARCH_DIR), Path(settings.BANK_MATERIALS_DIR)
    catalog = registry()
    paths = [root / "index.npz"]
    for source in catalog:
        pdf = materials / source["provenance"]["original_file"]
        paths.extend((pdf, pdf.with_suffix(".txt")))
    paths.extend(p for p in (root / "models").rglob("*") if p.is_file() and ".cache" not in p.parts)
    stamp = tuple((str(p), p.stat().st_size, p.stat().st_mtime_ns) for p in paths)
    with _INDEX_LOCK:
        return _load(str(root), str(materials), stamp, catalog_hash(catalog))


def retrieve_bank_context(
    company: dict, news: list[dict], *, as_of: date | None = None
) -> BankContext:
    start = perf_counter()
    if not news:
        return BankContext(diagnostics={"status": "no_news", "queries": 0})
    events: dict[str, dict] = {}
    for source in news:
        identifier = source.get("cluster_id") or source["source_id"]
        events.setdefault(identifier, source)
    news = list(events.values())
    queries = [
        "\n".join(
            [
                s["title"],
                s.get("text", "")[:600],
            ]
        )
        for s in news
    ]
    try:
        index = get_index()
        batches = index.search_batch(
            queries,
            as_of=as_of or date.today(),
            min_score=settings.BANK_SEARCH_MIN_SCORE,
            company_context=company.get("okved_name", ""),
        )
    except Exception as error:
        logger.warning("Bank retrieval unavailable: %s", type(error).__name__)
        return BankContext(
            limitations=[
                "Поиск по полным материалам банка недоступен; банковские основания не добавлены."
            ],
            diagnostics={"status": "unavailable", "queries": len(queries)},
        )
    by_id, outcomes = {}, []
    for article, hits in zip(news, batches, strict=True):
        event_id = article.get("cluster_id") or article["source_id"]
        outcomes.append(
            {"event_id": event_id, "document_id": hits[0]["document_id"] if hits else None}
        )
        for hit in hits:
            source = by_id.setdefault(hit["source_id"], {**hit, "retrieval_event_ids": []})
            if event_id not in source["retrieval_event_ids"]:
                source["retrieval_event_ids"].append(event_id)
    return BankContext(
        sources=list(by_id.values()),
        diagnostics={
            "status": "ready",
            "method": "bm25_dense_cross_encoder",
            "queries": len(queries),
            "events": outcomes,
            "duration_ms": round((perf_counter() - start) * 1000),
        },
    )


def sources_for_event(sources: list[dict], event_sources: list[dict]) -> list[dict]:
    identifiers = {s.get("cluster_id") or s["source_id"] for s in event_sources}
    return [
        s
        for s in sources
        if "retrieval_event_ids" not in s or identifiers.intersection(s["retrieval_event_ids"])
    ]


def sources_for_cards(sources: list[dict], cards: list[dict]) -> list[dict]:
    cited = {
        e["source_id"]
        for card in cards
        for e in card.get("grounding", {}).get("draft", card).get("bank_evidence", [])
    }
    return [s for s in sources if s["source_id"] in cited]


def resolve_index_source(source_id: str) -> dict | None:
    # Opening a saved citation needs neither model inference nor a current index.
    match = re.fullmatch(r"(BANK_[A-Z0-9_]+)_P([1-9][0-9]*)_C[0-9]+_V([0-9a-f]{8})", source_id)
    legacy = re.fullmatch(r"(BANK_[A-Z0-9_]+)_P([1-9][0-9]*)", source_id)
    if not match and not legacy:
        return None
    document_id, page = (match or legacy).groups()[:2]
    if len(page) > 6:
        return None
    version = match.group(3) if match else None
    for source in registry():
        if source["source_id"].rsplit("_P", 1)[0] != document_id:
            continue
        if int(page) > source["page_count"]:
            return None
        if version and source["provenance"]["original_sha256"][:8] != version:
            return None
        return {**source, "source_id": source_id, "page": int(page)}
    return None

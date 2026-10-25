"""Prepare the full local bank corpus outside the user request path."""

import hashlib
import json
import os
from pathlib import Path
from time import perf_counter
from urllib.parse import urlsplit

import httpx
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from agent.bank_search.corpus import CorpusError, local_file, read_documents
from agent.bank_search.index import build_index
from agent.bank_search.models import LocalModels, download_models, model_checksums
from agent.bank_search.service import catalog_hash, registry
from agent.bank_search.transcribe import (
    VISION_MODEL,
    VisionReader,
    transcribe,
    transcript_is_sound,
    write_transcript,
)
from agent.container import ALLOWED_MODELS


class Command(BaseCommand):
    help = "Построить локальный BM25 + dense + cross-encoder индекс полных TXT аналитики банка."

    def add_arguments(self, parser):
        parser.add_argument("--download-models", action="store_true")
        parser.add_argument(
            "--transcribe",
            action="store_true",
            help="Распознать PDF без TXT разрешённой моделью Qwen3-VL (нужен LLM_API_KEY).",
        )
        parser.add_argument("--materials", type=Path, default=settings.BANK_MATERIALS_DIR)
        parser.add_argument("--output", type=Path, default=settings.BANK_SEARCH_DIR)

    def handle(self, *args, **options):
        start = perf_counter()
        output = options["output"]
        try:
            catalog = registry()
            if options["transcribe"]:
                self.transcribe_missing(options["materials"], catalog)
            if options["download_models"]:
                download_models(output / "models")
            hashes = model_checksums(output / "models")
            documents = read_documents(options["materials"], catalog)
            index = build_index(documents, LocalModels(output / "models"))
            index.metadata.update(catalog_sha256=catalog_hash(catalog), model_files=hashes)
            index.save(output / "index.npz")
        except (CorpusError, OSError, ImportError, RuntimeError) as error:
            raise CommandError(str(error)) from error
        self.stdout.write(
            json.dumps(
                {
                    "documents": len(documents),
                    "pages": sum(len(d["pages"]) for d in documents),
                    "chunks": len(index.chunks),
                    "seconds": round(perf_counter() - start, 2),
                    "index": str(output / "index.npz"),
                },
                ensure_ascii=False,
            )
        )

    def transcribe_missing(self, materials: Path, catalog: list[dict]) -> None:
        """PDF кейса — сканы без текста: TXT рядом с ними делает модель распознавания.

        Готовая расшифровка остаётся, если в ней все страницы и ни одна не зациклилась.
        """
        missing = []
        for source in catalog:
            pdf = local_file(materials, source["provenance"]["original_file"])
            # Сверяем до распознавания: на чужой PDF не стоит тратить запросы к модели.
            digest = hashlib.sha256(pdf.read_bytes()).hexdigest()
            if digest != source["provenance"]["original_sha256"]:
                raise CorpusError(f"Изменён PDF: {pdf.name}")
            if not transcript_is_sound(pdf, source["page_count"]):
                missing.append((pdf, source["page_count"]))
        if not missing:
            return
        key = os.environ.get("LLM_API_KEY", "").strip()
        base_url = os.environ.get("LLM_BASE_URL", "").strip()
        model = os.environ.get("LLM_VISION_MODEL", VISION_MODEL).strip()
        if not key or model not in ALLOWED_MODELS or urlsplit(base_url).scheme != "https":
            raise CommandError(
                "Для распознавания нужны LLM_API_KEY, https-адрес LLM_BASE_URL "
                "и разрешённая кейсом LLM_VISION_MODEL."
            )
        with httpx.Client(timeout=httpx.Timeout(180, connect=10)) as client:
            reader = VisionReader(client, base_url=base_url, api_key=key, model=model)
            for pdf, pages in missing:
                write_transcript(pdf, transcribe(pdf, pages, reader))
                self.stdout.write(f"Распознан {pdf.name}: страниц {pages}.")

"""Prepare the full local bank corpus outside the user request path."""

import json
from pathlib import Path
from time import perf_counter

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from agent.bank_search.corpus import CorpusError, read_documents
from agent.bank_search.index import build_index
from agent.bank_search.models import LocalModels, download_models, model_checksums
from agent.bank_search.service import catalog_hash, registry


class Command(BaseCommand):
    help = "Построить локальный BM25 + dense + cross-encoder индекс полных TXT аналитики банка."

    def add_arguments(self, parser):
        parser.add_argument("--download-models", action="store_true")
        parser.add_argument("--materials", type=Path, default=settings.BANK_MATERIALS_DIR)
        parser.add_argument("--output", type=Path, default=settings.BANK_SEARCH_DIR)

    def handle(self, *args, **options):
        start = perf_counter()
        output = options["output"]
        try:
            if options["download_models"]:
                download_models(output / "models")
            hashes = model_checksums(output / "models")
            catalog = registry()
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

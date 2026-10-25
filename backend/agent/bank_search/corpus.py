"""Read every transcribed page and bind it to a catalogued PDF snapshot."""

import hashlib
import re
from pathlib import Path

PAGE = re.compile(r"^--- Страница (\d+) из (\d+) ---\s*$", re.MULTILINE)
CHUNK_CHARS = 650
OVERLAP = 150


class CorpusError(ValueError):
    """The local corpus/index cannot be used as bank evidence."""


def local_file(root: Path, filename: str) -> Path:
    path = (root / filename).resolve()
    if not filename or path.parent != root.resolve() or not path.is_file():
        raise CorpusError("Файл аналитики отсутствует или находится вне каталога.")
    return path


def read_documents(root: Path, catalog: list[dict]) -> list[dict]:
    documents = []
    for source in catalog:
        provenance = source["provenance"]
        pdf = local_file(root, provenance["original_file"])
        if hashlib.sha256(pdf.read_bytes()).hexdigest() != provenance["original_sha256"]:
            raise CorpusError(f"Изменён PDF: {pdf.name}")
        transcript = local_file(root, pdf.with_suffix(".txt").name)
        transcript_bytes = transcript.read_bytes()
        raw = transcript_bytes.decode("utf-8")
        markers = list(PAGE.finditer(raw))
        expected = source["page_count"]
        if [int(m[1]) for m in markers] != list(range(1, expected + 1)) or any(
            int(m[2]) != expected for m in markers
        ):
            raise CorpusError(f"Неполная или повторная нумерация страниц: {transcript.name}")
        pages = []
        for i, marker in enumerate(markers):
            end = markers[i + 1].start() if i + 1 < len(markers) else len(raw)
            text = raw[marker.end() : end].strip()
            if not text or "\ufffd" in text:
                raise CorpusError(f"Пустая или повреждённая страница: {transcript.name}")
            pages.append({"number": int(marker[1]), "text": text})
        document_id = source["source_id"].rsplit("_P", 1)[0]
        documents.append(
            {
                "id": document_id,
                "source": source,
                "transcript_sha256": hashlib.sha256(transcript_bytes).hexdigest(),
                "pages": pages,
            }
        )
    if not documents or len({d["id"] for d in documents}) != len(documents):
        raise CorpusError("Пустой каталог или повторные документы.")
    return documents


def chunks_for(document: dict) -> list[dict]:
    chunks = []
    for page in document["pages"]:
        text = page["text"]
        start = 0
        while start < len(text):
            end = min(len(text), start + CHUNK_CHARS)
            if end < len(text):
                # Prefer paragraph/line boundaries without dropping any characters.
                boundary = text.rfind("\n", start + CHUNK_CHARS // 2, end)
                if boundary < 0:
                    boundary = text.rfind(" ", start + CHUNK_CHARS // 2, end)
                if boundary > start:
                    end = boundary
            context_start = max(0, start - 600)
            context_end = min(len(text), end + 600)
            before = text.rfind("\n\n", 0, context_start)
            after = text.find("\n\n", context_end)
            context_start = before + 2 if before >= max(0, context_start - 300) else context_start
            context_end = after if 0 <= after <= context_end + 300 else context_end
            version = document["source"]["provenance"]["original_sha256"][:8]
            chunk_id = f"{document['id']}_P{page['number']}_C{start}_V{version}"
            chunks.append(
                {
                    "id": chunk_id,
                    "document_id": document["id"],
                    "page": page["number"],
                    "start": start,
                    "end": end,
                    "text": text[start:end],
                    "context": text[context_start:context_end],
                }
            )
            if end == len(text):
                break
            start = max(start + 1, end - OVERLAP)
    return chunks

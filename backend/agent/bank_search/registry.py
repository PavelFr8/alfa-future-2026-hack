"""Document identity and availability; content is read exclusively from full transcripts."""

import json
from datetime import date
from pathlib import Path

DOCUMENTS = Path(__file__).with_name("documents.json")


def load_documents(as_of: date | None = None, *, include_archived: bool = False) -> list[dict]:
    as_of = as_of or date.today()
    rows = json.loads(DOCUMENTS.read_text(encoding="utf-8"))
    return [
        row
        for row in rows
        if (include_archived or not row.get("archived"))
        and (row.get("published_at") or row.get("available_at"))
        and all(
            date.fromisoformat(row[key][:10]) <= as_of
            for key in ("published_at", "available_at")
            if row.get(key)
        )
    ]

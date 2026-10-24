"""Versioned excerpts of provided bank research; no generated bank stance."""

import json
from datetime import date
from pathlib import Path

CATALOG = Path(__file__).parent / "reference_data" / "bank_materials.json"


def load_bank_materials(as_of=None):
    as_of = as_of or date.today()
    rows = json.loads(CATALOG.read_text(encoding="utf-8"))
    return [row for row in rows if date.fromisoformat(row["published_at"][:10]) <= as_of]

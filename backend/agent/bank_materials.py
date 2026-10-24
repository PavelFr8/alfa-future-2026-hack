"""Verified excerpts from supplied PDFs, selected without generating a bank stance."""

import json
from datetime import date
from pathlib import Path

CATALOG = Path(__file__).parent / "reference_data" / "bank_materials.json"


def load_bank_materials(as_of=None, *, company=None, keywords=(), include_archived=False):
    as_of = as_of or date.today()
    rows = json.loads(CATALOG.read_text(encoding="utf-8"))
    rows = [
        row
        for row in rows
        if (include_archived or not row.get("archived"))
        and all(
            date.fromisoformat(row[key][:10]) <= as_of
            for key in ("published_at", "available_at")
            if row.get(key)
        )
        and (row.get("published_at") or row.get("available_at"))
    ]
    if company is None:
        return rows
    context = " ".join([company.get("okved_name", ""), *keywords]).casefold()

    rows = [
        row
        for row in rows
        if not row.get("sector_specific") or any(tag in context for tag in row.get("topics", []))
    ]

    def score(row):
        points = sum(3 for tag in row.get("topics", []) if tag in context)
        if company.get("has_credit") and "кредит" in row.get("topics", []):
            points += 2
        return points, row.get("published_at") or row.get("available_at") or ""

    return sorted(rows, key=score, reverse=True)[:4]

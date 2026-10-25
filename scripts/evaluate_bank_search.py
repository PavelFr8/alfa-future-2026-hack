"""Opt-in real-model quality/latency checks; no LLM calls or downloads."""

import argparse
import json
import os
import sys
from datetime import date
from pathlib import Path
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")


def main():
    import django

    django.setup()
    from agent.bank_search.service import get_index

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--as-of", type=date.fromisoformat, default=date.today())
    parser.add_argument("--min-score", type=float, default=-3.0)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    cases = json.loads((ROOT / "backend/agent/evals/bank_search.v1.json").read_text())
    started = perf_counter()
    index = get_index()
    load_seconds = perf_counter() - started
    started = perf_counter()
    results = index.search_batch(
        [c["query"] for c in cases], as_of=args.as_of, min_score=args.min_score
    )
    seconds = perf_counter() - started
    rows = []
    for case, hits in zip(cases, results, strict=True):
        selected = hits[0]["document_id"] if hits else None
        expected = case["documents"]
        rows.append(
            {
                **case,
                "selected": selected,
                "passed": selected in expected if expected else selected is None,
                "score": hits[0]["retrieval"]["rerank_score"] if hits else None,
                "pages": [h["page"] for h in hits],
            }
        )
    # A separate 20-news batch measures the intended report workload on warm models.
    workload = [c["query"] for c in cases if c["documents"]][:20]
    assert len(workload) == 20
    started = perf_counter()
    index.search_batch(workload, as_of=args.as_of, min_score=args.min_score)
    warm_seconds = perf_counter() - started
    report = {
        "models": index.models.signature,
        "cases": rows,
        "passed": sum(r["passed"] for r in rows),
        "total": len(rows),
        "load_seconds": round(load_seconds, 3),
        "evaluation_seconds": round(seconds, 3),
        "warm_20_news_seconds": round(warm_seconds, 3),
        "scope": "Hand-labelled local smoke set, not a general retrieval-quality benchmark.",
    }
    output = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(output)
    print(output)
    return 0 if report["passed"] == report["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

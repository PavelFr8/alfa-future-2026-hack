"""Separate completed analysis from ordinary source and company-data caveats."""

from agent.event_outcomes import excluded_fact_ids
from agent.grounding import uncovered_news_facts


def analysis_completion(report):
    facts = report.get("facts", [])
    experts = report.get("expert_cards", report.get("findings", []))
    interpreted = {
        fid
        for card in experts + report.get("strategy_cards", [])
        for fid in card.get("fact_ids", [])
    }
    excluded = excluded_fact_ids(report)
    uncovered = uncovered_news_facts(
        facts, experts + report.get("strategy_cards", []), report.get("sources", [])
    )
    missing = [fid for fid in uncovered if fid not in excluded]
    cited = {e["source_id"] for fact in facts for e in fact.get("evidence", [])}
    sources = report.get("sources", [])
    errors = [
        item.get("role", "unknown")
        for item in report.get("trace", [])
        if item.get("error")
        and not item.get("response_retry")
        and not item.get("recovered")
        and not item.get("handled_by_exclusion")
    ]
    incomplete = bool(
        missing
        or errors
        or (not experts and not excluded)
        or (sources and not facts and not excluded)
    )
    return {
        "status": "partial" if incomplete else "completed",
        "coverage": {
            "selected_publications": len(sources),
            "supporting_publications": len(cited),
            "verified_facts": len(facts),
            "interpreted_facts": len(facts) - len(uncovered),
            "directly_referenced_facts": sum(fact["id"] in interpreted for fact in facts),
            "personal_opinions": len(experts),
            "strategic_insights": len(report.get("strategy_cards", [])),
            "uninterpreted_fact_ids": missing,
            "excluded_fact_ids": sorted(excluded),
            "excluded_events": sum(
                event.get("attempts") == 2 for event in report.get("excluded_events", [])
            ),
            "publications_without_facts": [
                s["source_id"] for s in sources if s["source_id"] not in cited
            ],
            "failed_stages": errors,
        },
    }


def with_completion(result):
    """Refresh metadata for saved expert reports without changing canonical text/cards."""
    report = (result or {}).get("expert_analysis")
    if not report or report.get("analysis_mode") != "expert_cards":
        return result
    completion = analysis_completion(report)
    return {**result, "expert_analysis": {**report, **completion}}

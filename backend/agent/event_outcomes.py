"""A news event is excluded only after its second unsuccessful analysis attempt."""

from agent.expert_workflow import event_packets
from agent.grounding import CHECK_DIMENSIONS, uncovered_news_facts


def excluded_after_second_review(state, findings, review, trace):
    missing = set(uncovered_news_facts(state["facts"], findings, state["sources"]))
    assessments = {row["id"]: row for row in review["assessments"]}
    excluded = []
    for packet in event_packets(state["facts"], state["sources"]):
        fact_ids = [fact["id"] for fact in packet["facts"] if fact["id"] in missing]
        if not fact_ids:
            continue
        identifier = packet["id"]
        checks = assessments.get(identifier, {})
        reasons = [
            checks[key]["reason"]
            for key in CHECK_DIMENSIONS
            if key in checks and not checks[key]["supported"]
        ]
        reasons += [
            error
            for error in state.get("grounding_errors", [])
            if error.startswith(identifier + ":")
        ]
        excluded.append(
            {
                "id": identifier,
                "fact_ids": fact_ids,
                "source_ids": [source["source_id"] for source in packet["sources"]],
                "title": packet["sources"][0]["title"],
                "attempts": 2,
                "reasons": list(dict.fromkeys(reasons))
                or ["После одной доработки подтверждённый вывод не получен."],
            }
        )
    excluded_ids = {event["id"] for event in excluded}
    terminal_ids = excluded_ids | {card["id"] for card in findings}
    excluded_facts = {fid for event in excluded for fid in event["fact_ids"]}
    for entry in trace:
        cards = set(entry.get("card_ids", []))
        checked_facts = set(entry.get("reviewed_fact_ids", []))
        terminal_cards = cards and cards <= terminal_ids and cards & excluded_ids
        terminal_facts = checked_facts and checked_facts <= excluded_facts
        if entry.get("error") and (terminal_cards or terminal_facts):
            entry["handled_by_exclusion"] = True
    return excluded


def excluded_fact_ids(report):
    return {
        fid
        for event in report.get("excluded_events", [])
        if event.get("attempts") == 2
        for fid in event.get("fact_ids", [])
    }

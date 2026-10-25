"""Bound independent reviews without losing evidence or cross-card comparison."""

import re

from agent.bank_search.service import sources_for_cards
from agent.expert_workflow import compact_card, review_card
from agent.failures import record_stage_failure, unavailable_review
from agent.grounding import CHECK_DIMENSIONS
from agent.llm import AgentError
from agent.schemas.outputs import GroundedReview

REVIEW_BATCH_SIZE = 3


def review_batches(runner, state, findings, locked_ids, trace):
    from agent.orchestrator import IncompleteAnalysis, model_company

    facts = state["facts"]
    groups = [
        findings[i : i + REVIEW_BATCH_SIZE] for i in range(0, len(findings), REVIEW_BATCH_SIZE)
    ]
    # Even facts without a valid draft require independent verification.
    cited = {
        fid
        for card in findings + [c for c in state["findings"] if c["id"] in locked_ids]
        for fid in card["fact_ids"]
    }
    remaining = [fact for fact in facts if fact["id"] not in cited]
    batches = [
        (
            group,
            [f for f in facts if f["id"] in {fid for card in group for fid in card["fact_ids"]}],
        )
        for group in groups
    ]
    batches.extend(
        ([], remaining[i : i + REVIEW_BATCH_SIZE])
        for i in range(0, len(remaining), REVIEW_BATCH_SIZE)
    )
    assessments, issues, approved, denied = [], [], set(), set()
    for group, batch_facts in batches:
        ids = {card["id"] for card in group}
        source_ids = {e["source_id"] for fact in batch_facts for e in fact["evidence"]}
        payload = {
            "company": model_company(state["company"]),
            "findings": [review_card(card) for card in group],
            "approved_expert_cards": [
                compact_card(c) for c in state["findings"] if c["id"] in locked_ids
            ],
            "other_candidate_cards": [compact_card(c) for c in findings if c["id"] not in ids],
            "review_scope": "batch_cards_only",
            "facts": batch_facts,
            "sources": [s for s in state["sources"] if s["source_id"] in source_ids],
            "bank_sources": sources_for_cards(state.get("bank_sources", []), group),
            "capabilities": state["company"].get("analysis_capabilities", {}),
        }
        try:
            result = runner._step("reasoned_reviewer", GroundedReview, payload, trace)
            if {c["id"] for c in result["assessments"]} != ids:
                raise IncompleteAnalysis(
                    "Ревью не содержит отдельной проверки каждого вывода.", trace
                )
        except IncompleteAnalysis as error:
            if not runner.partial_on_model_error:
                raise
            trace[:] = error.trace
            reason = "Проверка группы не завершена; вывод не опубликован."
            result = {
                "approved_fact_ids": [],
                "assessments": [
                    {
                        "id": identifier,
                        **{key: {"supported": False, "reason": reason} for key in CHECK_DIMENSIONS},
                    }
                    for identifier in sorted(ids)
                ],
                "issues": [f"{', '.join(sorted(ids)) or 'Факты'}: {error}"],
            }
        except AgentError:
            raise
        except Exception as error:
            if not runner.partial_on_model_error:
                raise
            reason = record_stage_failure(trace, "reasoned_reviewer", error, sorted(ids))
            result = unavailable_review(ids, reason)
        # Apply contradictions only inside the group that produced the verdict.
        # Mentioning a comparison card cannot revoke its independent approval.
        scoped_issues, outside_issues = [], []
        for issue in result["issues"]:
            mentioned = set(re.findall(r"\bI[1-9][0-9]{0,2}\b", issue))
            if mentioned and not mentioned & ids:
                outside_issues.append(issue)
                continue
            scoped_issues.append(issue)
            targets = mentioned & ids
            for check in result["assessments"]:
                if check["id"] in targets:
                    check["evidence"] = {"supported": False, "reason": issue[:500]}
        if trace:
            trace[-1]["assessments"] = result["assessments"]
            trace[-1]["reviewed_fact_ids"] = [fact["id"] for fact in batch_facts]
            if outside_issues:
                trace[-1]["out_of_scope_issues"] = outside_issues
        approved.update(result["approved_fact_ids"])
        denied.update({f["id"] for f in batch_facts} - set(result["approved_fact_ids"]))
        assessments.extend(result["assessments"])
        issues.extend(scoped_issues)
    # A shared fact rejected in any group must not reappear through another group.
    return {
        "approved_fact_ids": sorted(approved - denied),
        "assessments": assessments,
        "issues": issues,
    }

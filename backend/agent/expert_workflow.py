"""Independent event opinions followed by strategy over immutable approved cards."""

import hashlib
import json
import re
from copy import deepcopy
from datetime import datetime

from agent.bank_search.service import sources_for_cards, sources_for_event
from agent.evidence import validate_recommendation_evidence
from agent.failures import record_stage_failure
from agent.grounding import (
    CHECK_DIMENSIONS,
    grounding_integrity,
    observation_catalog,
    resolve_finding,
    validate_grounded_finding,
)
from agent.schemas.outputs import GroundedFinding, GroundedReview, StrategicAnalysis
from agent.tools.company_news import select_excerpt


def card_hash(card):
    return hashlib.sha256(
        json.dumps(card, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def compact_card(card):
    """Select canonical text verbatim; do not resend expanded provenance as context."""
    return {**deepcopy(card["grounding"]["draft"]), "card_sha256": card_hash(card)}


def review_card(card):
    """One copy of model prose, clearly separated from backend-owned quantities."""
    return {
        **compact_card(card),
        "backend_observations": deepcopy(card["grounding"]["observations"]),
    }


def preserve_supported_fields(previous, candidate, checks):
    """Treat a repair as a patch: retain text already supported by the reviewer."""
    if not previous or not checks or not checks.get("distinct", {}).get("supported", False):
        return candidate, []
    fields = []
    if all(
        checks.get(key, {}).get("supported", False) for key in ("evidence", "inference", "scope")
    ):
        fields.extend(("inference", "alternative", "client_takeaway"))
    if checks.get("decision", {}).get("supported", False):
        fields.extend(("decision", "verification"))
    if checks.get("evidence", {}).get("supported", False):
        fields.extend(("bank_relation", "bank_view", "bank_evidence"))
    fields = [field for field in fields if field in previous]
    patched = {**candidate, **{field: deepcopy(previous[field]) for field in fields}}
    if fields and checks.get("evidence", {}).get("supported", False):
        # A preserved claim must not lose the references that justified it.
        for key in ("observations", "fact_ids", "company_fields"):
            patched[key] = list(dict.fromkeys(previous.get(key, []) + candidate.get(key, [])))
    return patched, fields


def event_packets(facts, sources):
    """Keep separate views of the same event in one packet with a stable backend ID."""
    by_source = {source["source_id"]: source for source in sources}
    groups = {}
    for source in sources:
        key = source.get("cluster_id") or source["source_id"]
        if key not in groups:
            groups[key] = {"id": f"I{len(groups) + 1}", "sources": [], "facts": []}
        groups[key]["sources"].append(source)
    for fact in facts:
        source = by_source[fact["evidence"][0]["source_id"]]
        key = source.get("cluster_id") or source["source_id"]
        groups[key]["facts"].append(fact)
    return [packet for packet in groups.values() if packet["facts"]]


def recommendation(draft):
    return {
        "id": "R" + draft["id"][1:],
        "action": draft["verification"],
        "rationale": draft["decision"],
        "finding_ids": [draft["id"]],
    }


class ExpertWorkflow:
    def _expert_analyst(self, state):
        from agent.llm import AgentError
        from agent.orchestrator import IncompleteAnalysis, model_company

        trace = list(state["trace"])
        catalog = observation_catalog(state["company"])
        approved = set(state.get("review", {}).get("approved_finding_ids", []))
        old = {item["id"]: item for item in state["findings"]}
        drafts, findings, actions, errors = [], [], [], []
        for packet in event_packets(state["facts"], state["sources"]):
            identifier = packet["id"]
            bank_sources = sources_for_event(state.get("bank_sources", []), packet["sources"])
            if state["attempt"] and identifier in approved and identifier in old:
                finding = deepcopy(old[identifier])
                draft = finding["grounding"]["draft"]
                findings.append(finding)
                drafts.append(draft)
                actions.append(recommendation(draft))
                continue
            payload = {
                "as_of": state.get("as_of"),
                "company": model_company(state["company"]),
                "observations": catalog,
                "bank_sources": bank_sources,
                "facts": packet["facts"],
                "event_sources": [
                    {
                        **source,
                        "text": select_excerpt(
                            source.get("text", ""),
                            [
                                state["company"].get("region", ""),
                                state["company"].get("okved_name", ""),
                            ],
                        ),
                    }
                    for source in packet["sources"]
                ],
                "event_id": identifier,
                "capabilities": state["company"].get("analysis_capabilities", {}),
                "context_facts": [
                    fact
                    for fact in state["facts"]
                    if fact["id"] not in {item["id"] for item in packet["facts"]}
                ],
            }
            if state["attempt"]:
                # The repair must see what it was compared against. These facts are
                # context only: the response schema still permits this event's IDs only.
                payload["approved_expert_cards"] = [
                    compact_card(item) for item in old.values() if item["id"] in approved
                ]
                assessments = state.get("review", {}).get("assessments", [])
                payload["review"] = [row for row in assessments if row["id"] == identifier]
                payload["previous_draft"] = next(
                    (draft for draft in state.get("drafts", []) if draft["id"] == identifier),
                    old.get(identifier, {}).get("grounding", {}).get("draft"),
                )
                payload["validation_errors"] = [
                    error
                    for error in state.get("grounding_errors", [])
                    if error.startswith(identifier + ":")
                ]
            try:
                draft = self._step("news_expert", GroundedFinding, payload, trace)
            except IncompleteAnalysis as error:
                if not self.partial_on_model_error:
                    raise
                trace[:] = error.trace
                errors.append(f"{identifier}: {error}")
                continue
            except AgentError:
                raise
            except Exception as error:
                if not self.partial_on_model_error:
                    raise
                detail = record_stage_failure(trace, "news_expert", error, [identifier])
                errors.append(f"{identifier}: {detail}")
                continue
            if state["attempt"]:
                checks = next(
                    (row for row in payload.get("review", []) if row["id"] == identifier), {}
                )
                draft, preserved = preserve_supported_fields(
                    payload.get("previous_draft"), draft, checks
                )
                if preserved:
                    trace[-1]["preserved_fields"] = {identifier: preserved}
            draft = {**draft, "id": identifier, "scope": "event"}
            issues = validate_grounded_finding(
                draft, state["company"], catalog, packet["facts"], bank_sources
            )
            if draft.get("expert_ids"):
                issues.append("Новостной эксперт не ссылается на мнения других агентов")
            drafts.append(draft)
            if issues:
                errors.extend(f"{identifier}: {issue}" for issue in issues)
                continue
            findings.append(resolve_finding(draft, catalog))
            actions.append(recommendation(draft))
        return {
            "drafts": drafts,
            "findings": findings,
            "recommendations": actions,
            "trace": trace,
            "grounding_errors": errors,
        }

    def _strategist(self, state):
        from agent.llm import AgentError
        from agent.orchestrator import IncompleteAnalysis, model_company

        # The first reviewer has finished. These are the canonical, immutable opinions.
        experts = deepcopy(state["findings"])
        hashes = {item["id"]: card_hash(item) for item in experts}
        trace = list(state["trace"])
        catalog = observation_catalog(state["company"])
        by_id = {item["id"]: item for item in experts}
        from agent.event_outcomes import excluded_fact_ids

        excluded = excluded_fact_ids(state)
        accepted = {card["id"]: deepcopy(card) for card in state.get("approved_strategy_cards", [])}
        if accepted:
            seed_errors = grounding_integrity(
                {
                    "pipeline": "grounded",
                    "analysis_mode": "expert_cards",
                    "company": state["company"],
                    "facts": state["facts"],
                    "bank_sources": state.get("bank_sources", []),
                    "as_of": state["as_of"],
                    "expert_cards": experts,
                    "expert_card_hashes": hashes,
                    "strategy_cards": list(accepted.values()),
                    "findings": experts + list(accepted.values()),
                    "recommendations": [],
                }
            )
            if seed_errors:
                raise AgentError(
                    "Сохранённые стратегические карточки нарушают целостность оснований."
                )
        feedback = list(state.get("strategy_feedback", []))
        previous = deepcopy(state.get("strategy_previous_draft", []))
        pending_checks = deepcopy(state.get("strategy_pending_checks", {}))
        for _attempt in range(state.get("strategy_attempt", 0), 2):
            if not experts:
                break
            payload = {
                "company": model_company(state["company"]),
                "observations": catalog,
                "bank_sources": sources_for_cards(state.get("bank_sources", []), experts),
                "expert_cards": [compact_card(card) for card in experts],
                "facts": [fact for fact in state["facts"] if fact["id"] not in excluded],
                "capabilities": state["company"].get("analysis_capabilities", {}),
                "approved_strategy_cards": [compact_card(card) for card in accepted.values()],
                "review": feedback,
                "previous_draft": previous,
                "candidate_ids": state.get(
                    "requested_strategy_ids",
                    [
                        identifier
                        for identifier in ("I101", "I102", "I103")
                        if identifier not in accepted
                    ],
                ),
            }
            if not payload["candidate_ids"]:
                break
            try:
                drafts = self._step("strategist", StrategicAnalysis, payload, trace)["findings"]
                if _attempt:
                    for entry in trace:
                        if entry.get("role") == "strategist" and entry.get("error"):
                            entry["recovered"] = True
            except IncompleteAnalysis as error:
                trace[:] = error.trace
                feedback = [str(error)]
                continue
            candidates, errors = [], []
            for draft in drafts:
                if _attempt or pending_checks:
                    previous_card = next(
                        (row for row in previous if row["id"] == draft["id"]), None
                    )
                    draft, preserved = preserve_supported_fields(
                        previous_card, draft, pending_checks.get(draft["id"], {})
                    )
                    if preserved:
                        trace[-1].setdefault("preserved_fields", {})[draft["id"]] = preserved
                refs = draft["expert_ids"]
                linked_facts = {
                    fid for ref in refs if ref in by_id for fid in by_id[ref]["fact_ids"]
                }
                linked_fields = {
                    field for ref in refs if ref in by_id for field in by_id[ref]["company_fields"]
                }
                # Provenance follows immutable parent cards; do not ask the model to recopy it.
                draft = {
                    **draft,
                    "fact_ids": sorted(set(draft.get("fact_ids", [])) | linked_facts),
                    "company_fields": sorted(set(draft.get("company_fields", [])) | linked_fields),
                }
                issues = validate_grounded_finding(
                    draft, state["company"], catalog, state["facts"], state.get("bank_sources", [])
                )
                if not set(refs) <= set(by_id) or len(refs) != len(set(refs)):
                    issues.append("expert_ids: неизвестное или повторное экспертное мнение")
                if not set(draft["fact_ids"]) <= linked_facts:
                    issues.append("Новая новостная причинность вне цитируемых экспертных карточек")
                if draft["id"] in accepted:
                    issues.append("Нельзя заменять уже одобренный стратегический вывод")
                if issues:
                    errors.extend(f"{draft['id']}: {issue}" for issue in issues)
                else:
                    candidates.append(resolve_finding(draft, catalog))
            if not candidates:
                feedback = errors
                if not drafts:
                    break
                previous = drafts
                continue
            try:
                review = self._step(
                    "strategy_reviewer",
                    GroundedReview,
                    {
                        **payload,
                        "findings": [review_card(card) for card in candidates],
                        "sources": state["sources"],
                    },
                    trace,
                )
            except IncompleteAnalysis as error:
                trace[:] = error.trace
                feedback = [str(error)]
                previous = drafts
                continue
            if _attempt:
                for entry in trace:
                    if entry.get("role") == "strategy_reviewer" and entry.get("error"):
                        entry["recovered"] = True
            for issue in review["issues"]:
                targets = set(re.findall(r"\bI[1-9][0-9]{0,2}\b", issue))
                for check in review["assessments"]:
                    if check["id"] in targets:
                        check["evidence"] = {"supported": False, "reason": issue[:500]}
            assessments = {row["id"]: row for row in review["assessments"]}
            if set(assessments) != {item["id"] for item in candidates}:
                feedback = ["Нет отдельной проверки каждого стратегического вывода."]
                previous = drafts
                continue
            trace[-1]["assessments"] = review["assessments"]
            feedback = errors + list(review["issues"])
            for item in candidates:
                checks = assessments[item["id"]]
                missing_facts = set(item["fact_ids"]) - set(review["approved_fact_ids"])
                if missing_facts:
                    checks["evidence"] = {
                        "supported": False,
                        "reason": "Ревью не одобрило использованные факты: "
                        + ", ".join(sorted(missing_facts)),
                    }
                supported = all(checks[key]["supported"] for key in CHECK_DIMENSIONS)
                if supported:
                    accepted[item["id"]] = item
                else:
                    feedback.extend(
                        f"{item['id']}/{key}: {checks[key]['reason']}"
                        for key in CHECK_DIMENSIONS
                        if not checks[key]["supported"]
                    )
            if not feedback:
                break
            pending_checks = assessments
            previous = [draft for draft in drafts if draft["id"] not in accepted]
        if hashes != {item["id"]: card_hash(item) for item in experts}:
            raise IncompleteAnalysis("Экспертные карточки изменены при синтезе.", trace)
        strategies = list(accepted.values())
        actions = list(state["recommendations"]) + [
            recommendation(item["grounding"]["draft"]) for item in strategies
        ]
        all_findings = experts + strategies
        validate_recommendation_evidence(
            company=state["company"],
            facts=state["facts"],
            findings=all_findings,
            recommendations=actions,
            sources=state["sources"],
            as_of=datetime.fromisoformat(state["as_of"]).date(),
        )
        # Evidence enrichment is idempotent; verify the actual published expert copy too.
        if hashes != {item["id"]: card_hash(item) for item in experts}:
            raise IncompleteAnalysis("Основания экспертных карточек изменены при сборке.", trace)
        limitations = list(state["limitations"])
        if feedback:
            limitations.extend(feedback)
        if experts and not strategies:
            limitations.append("Отдельных одобренных стратегических инсайтов не сформировано.")
        return {
            "expert_cards": experts,
            "strategy_cards": strategies,
            "expert_card_hashes": hashes,
            "findings": all_findings,
            "recommendations": actions,
            "trace": trace,
            "limitations": limitations,
        }

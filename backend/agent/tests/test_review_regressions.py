"""Fault injection and saved-report validation found during pre-commit review."""

from copy import deepcopy

import pytest

from agent.grounding import observation_catalog, resolve_finding
from agent.llm import AgentError
from agent.orchestrator import Orchestrator
from agent.reporting import publish
from agent.tests.test_expert_workflow import CARD, COMPANY, Tools, review, strategy
from agent.tests.test_orchestrator import RESEARCH, SOURCE, FakeLLM


def report_with_strategy():
    llm = FakeLLM([RESEARCH, CARD, review(["I1"]), {"findings": [strategy()]}, review(["I101"])])
    return Orchestrator(llm, Tools(), expert_pipeline=True).run("U_1")


def test_strategy_gateway_unavailability_keeps_approved_experts():
    from agent.llm import GatewayUnavailable

    class FailingLLM(FakeLLM):
        def complete(self, system, payload):
            if "expert_cards" in payload:
                raise GatewayUnavailable("Шлюз временно недоступен")
            return super().complete(system, payload)

    llm = FailingLLM([RESEARCH, CARD, review(["I1"])])
    result = Orchestrator(llm, Tools(), expert_pipeline=True, partial_on_model_error=True).run(
        "U_1"
    )
    assert result["expert_cards"][0]["grounding"]["draft"] == CARD
    assert result["strategy_cards"] == []
    assert result["status"] == "partial"
    assert result["trace"][-1]["error"] == "gateway_unavailable"


def test_authorization_error_stays_fatal():
    class Unauthorized(FakeLLM):
        def complete(self, system, payload):
            if "expert_cards" in payload:
                raise AgentError("LLM-шлюз вернул HTTP 401.")
            return super().complete(system, payload)

    llm = Unauthorized([RESEARCH, CARD, review(["I1"])])
    with pytest.raises(AgentError, match="401"):
        Orchestrator(llm, Tools(), expert_pipeline=True, partial_on_model_error=True).run("U_1")


def test_omitted_fact_approval_is_explained_and_retried():
    omitted = {**review(["I101"]), "approved_fact_ids": []}
    llm = FakeLLM(
        [
            RESEARCH,
            CARD,
            review(["I1"]),
            {"findings": [strategy()]},
            omitted,
            {"findings": [strategy()]},
            review(["I101"]),
        ]
    )
    result = Orchestrator(llm, Tools(), expert_pipeline=True).run("U_1")
    assert len(result["strategy_cards"]) == 1
    assert [row["role"] for row in result["trace"]].count("strategist") == 2
    assert "F1" in " ".join(llm.calls[5][1]["review"])


def test_publication_rejects_strategy_with_news_not_in_parent_expert():
    result = report_with_strategy()
    result["facts"].append({**deepcopy(RESEARCH["facts"][0]), "id": "F2"})
    draft = {**result["strategy_cards"][0]["grounding"]["draft"], "fact_ids": ["F1", "F2"]}
    altered = resolve_finding(draft, observation_catalog(result["company"]))
    result["strategy_cards"][0] = altered
    result["findings"][-1] = altered
    with pytest.raises(ValueError, match="неподтверждёнными"):
        publish(result)


def test_publication_rejects_strategy_changed_to_event_scope():
    result = report_with_strategy()
    draft = {**result["strategy_cards"][0]["grounding"]["draft"], "scope": "event"}
    altered = resolve_finding(draft, observation_catalog(result["company"]))
    result["strategy_cards"][0] = altered
    result["findings"][-1] = altered
    with pytest.raises(ValueError, match="неподтверждёнными"):
        publish(result)


def test_publication_rejects_duplicate_source_ids():
    result = report_with_strategy()
    result["sources"].append(deepcopy(SOURCE))
    with pytest.raises(ValueError, match="неподтверждёнными"):
        publish(result)


def test_preserved_text_keeps_its_evidence_references():
    from agent.expert_workflow import preserve_supported_fields

    checks = review(["I1"])["assessments"][0]
    checks["decision"]["supported"] = False
    candidate = {**CARD, "fact_ids": [], "company_fields": ["okved_name"]}
    patched, _ = preserve_supported_fields(CARD, candidate, checks)
    assert patched["inference"] == CARD["inference"]
    assert patched["fact_ids"] == ["F1"]
    assert set(patched["company_fields"]) == {"okved_name", "has_credit"}


def test_bank_opinion_cannot_hide_behind_unavailable_status():
    from agent.grounding import validate_grounded_finding

    invented = {
        **CARD,
        "bank_relation": "unavailable",
        "bank_view": "Банк считает клиента надёжным.",
    }
    assert validate_grounded_finding(invented, COMPANY, {}, RESEARCH["facts"])


def test_retry_review_failure_retains_first_round_approved_card():
    from agent.llm import CompletionError

    source2 = {**SOURCE, "source_id": "a2", "cluster_id": "c2"}
    fact2 = {
        **deepcopy(RESEARCH["facts"][0]),
        "id": "F2",
        "evidence": [{"source_id": "a2", "quote": SOURCE["title"]}],
    }
    card2 = {**CARD, "id": "I2", "fact_ids": ["F2"]}
    rejected = review(["I1", "I2"])
    rejected["approved_fact_ids"] = ["F1", "F2"]
    rejected["assessments"][1]["inference"]["supported"] = False

    class SecondReviewFails(FakeLLM):
        reviews = 0

        def complete(self, system, payload):
            if "review_scope" in payload:
                self.reviews += 1
                if self.reviews == 2:
                    raise CompletionError("Ответ ревью не завершён")
            return super().complete(system, payload)

    llm = SecondReviewFails([{"facts": RESEARCH["facts"] + [fact2]}, CARD, card2, rejected, card2])
    result = Orchestrator(
        llm, Tools(sources=[SOURCE, source2]), expert_pipeline=True, partial_on_model_error=True
    ).run("U_1")
    assert [card["id"] for card in result["expert_cards"]] == ["I1"]
    assert result["expert_cards"][0]["grounding"]["draft"] == CARD
    assert result["status"] == "partial"


def test_negated_bankruptcy_decision_does_not_authorize_completed_stage():
    from agent.grounding import validate_grounded_finding

    facts = [
        {
            "id": "F1",
            "statement": (
                "В суд поступило заявление о банкротстве. Компания ещё не признана банкротом."
            ),
        }
    ]
    wrong = {
        **CARD,
        "inference": "Обанкротившийся оператор меняет условия работы с клиентами компании.",
    }
    assert validate_grounded_finding(wrong, COMPANY, {}, facts)


def test_caveat_about_payers_is_not_rejected_as_customer_claim():
    from agent.grounding import validate_grounded_finding

    caveat = {
        **CARD,
        "inference": "Число плательщиков не доказывает число клиентов и опыт работы с заказчиками.",
    }
    assert validate_grounded_finding(caveat, COMPANY, {}, RESEARCH["facts"]) == []


def test_mixed_alphabet_participant_name_from_source_is_preserved():
    from agent.grounding import validate_grounded_finding

    facts = [{"id": "F1", "statement": "Компания РосBank сохранила условия кредитных договоров."}]
    named = {
        **CARD,
        "inference": (
            "Решение РосBank может поддерживать стоимость финансирования по плавающему договору."
        ),
    }
    assert validate_grounded_finding(named, COMPANY, {}, facts) == []


def test_company_only_analysis_cannot_use_strategy_id_namespace():
    from agent.schemas.outputs import GroundedAnalysis

    invalid = {**CARD, "id": "I101", "scope": "company", "fact_ids": []}
    llm = FakeLLM([{"findings": [invalid]}])
    runner = Orchestrator(llm, Tools(), expert_pipeline=True)
    payload = {"company": COMPANY, "observations": {}, "facts": []}
    with pytest.raises(AgentError):
        runner._step("reasoner", GroundedAnalysis, payload, [])


def test_corrupt_kept_strategy_is_rejected_before_another_model_call():
    result = report_with_strategy()
    kept = deepcopy(result["strategy_cards"][0])
    kept["grounding"]["draft"]["expert_ids"] = ["I999"]
    state = {
        **result,
        "findings": result["expert_cards"],
        "approved_strategy_cards": [kept],
        "trace": [],
    }
    llm = FakeLLM([])
    with pytest.raises(AgentError, match="Сохранён"):
        Orchestrator(llm, Tools(), expert_pipeline=True)._strategist(state)
    assert llm.calls == []


def test_unknown_usage_is_not_presented_as_known_zero_cost():
    from agent.artifacts import usage_summary

    usage = usage_summary(
        {
            "company_id": "U_1",
            "run_id": "test",
            "trace": [
                {"role": "strategist", "usage": {}, "usage_unknown": True},
            ],
        }
    )
    assert usage["total_tokens"] == 0
    assert usage["unknown_usage_calls"] == 1
    assert not usage["total_tokens_known"]

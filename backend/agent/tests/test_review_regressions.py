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


def test_invalid_draft_gets_exactly_one_chance_to_be_fixed():
    invalid_draft = {**CARD, "inference": CARD["inference"] + " Рост спроса на 25 процентов."}
    llm = FakeLLM([RESEARCH, invalid_draft, review([]), CARD, review(["I1"]), {"findings": []}])
    result = Orchestrator(llm, Tools(), expert_pipeline=True).run("U_1")
    assert result["status"] == "completed"
    assert result["coverage"]["uninterpreted_fact_ids"] == []
    assert result["coverage"]["excluded_fact_ids"] == []
    assert len([t for t in result["trace"] if t["role"] == "news_expert"]) == 2


def test_second_semantic_rejection_excludes_event_without_a_third_attempt():
    rejected = review(["I1"])
    rejected["assessments"][0]["inference"] = {
        "supported": False,
        "reason": "Вывод не следует из новостного факта.",
    }
    llm = FakeLLM([RESEARCH, CARD, rejected, CARD, rejected])
    result = Orchestrator(llm, Tools(), expert_pipeline=True).run("U_1")
    assert result["status"] == "completed"
    assert result["expert_cards"] == []
    assert result["coverage"]["uninterpreted_fact_ids"] == []
    assert result["coverage"]["excluded_fact_ids"] == ["F1"]
    assert result["coverage"]["interpreted_facts"] == 0
    assert result["excluded_events"][0]["attempts"] == 2
    assert len([t for t in result["trace"] if t["role"] == "news_expert"]) == 2
    assert "Вывод не следует" in str(result["excluded_events"])


def test_semantic_rejection_then_approval_keeps_event_and_passes_feedback():
    rejected = review(["I1"])
    rejected["assessments"][0]["inference"] = {
        "supported": False,
        "reason": "Нужна оговорка об условиях кредитного договора.",
    }
    llm = FakeLLM([RESEARCH, CARD, rejected, CARD, review(["I1"]), {"findings": []}])
    result = Orchestrator(llm, Tools(), expert_pipeline=True).run("U_1")
    assert result["status"] == "completed"
    assert len(result["expert_cards"]) == 1
    assert result["excluded_events"] == []
    assert llm.calls[3][1]["previous_draft"] == CARD
    assert "оговорка" in llm.calls[3][1]["review"][0]["inference"]["reason"]


def test_thirteen_missing_facts_get_one_repair_and_terminal_outcomes():
    sources = [{**SOURCE, "source_id": f"a{i}", "cluster_id": f"c{i}"} for i in range(1, 16)]
    facts = [
        {
            **deepcopy(RESEARCH["facts"][0]),
            "id": f"F{i}",
            "evidence": [{"source_id": f"a{min(i, 15)}", "quote": SOURCE["title"]}],
        }
        for i in range(1, 17)
    ]
    facts[-1]["evidence"][0]["source_id"] = "a1"
    cards = [{**CARD, "id": f"I{i}", "fact_ids": [f"F{i}"]} for i in range(1, 16)]
    cards[0]["fact_ids"].append("F16")

    def reviews(items, rejected_ids):
        results = []
        for start in range(0, len(items), 3):
            group = items[start : start + 3]
            verdict = review([c["id"] for c in group])
            verdict["approved_fact_ids"] = list(
                dict.fromkeys(fid for c in group for fid in c["fact_ids"])
            )
            for checks in verdict["assessments"]:
                if checks["id"] in rejected_ids:
                    checks["inference"] = {
                        "supported": False,
                        "reason": "Механизм влияния требует доработки с учётом условий договора.",
                    }
            results.append(verdict)
        return results

    rejected = {f"I{i}" for i in range(3, 16)}
    assert len(rejected) == 13
    first_reviews = reviews(cards, rejected)
    second_reviews = reviews(cards[2:], {"I15"})
    llm = FakeLLM(
        [{"facts": facts}, *cards, *first_reviews, *cards[2:], *second_reviews, {"findings": []}]
    )
    result = Orchestrator(
        llm, Tools(sources=sources), expert_pipeline=True, max_total_tokens=None
    ).run("U_1", limit=20)
    assert result["status"] == "completed"
    assert result["coverage"]["verified_facts"] == 16
    assert result["coverage"]["interpreted_facts"] == 15
    assert result["coverage"]["uninterpreted_fact_ids"] == []
    assert result["coverage"]["excluded_fact_ids"] == ["F15"]
    assert len(result["expert_cards"]) == 14
    calls = [p["event_id"] for _, p in llm.calls if p.get("event_id")]
    assert calls.count("I1") == calls.count("I2") == 1
    assert all(calls.count(identifier) == 2 for identifier in rejected)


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


def test_omitted_fact_approval_is_explained_and_fixed_on_second_pass():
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


def test_saved_strategy_gets_only_its_single_remaining_attempt():
    original = report_with_strategy()
    idea = {**strategy(), "id": "I102"}
    rejected = review(["I102"])
    rejected["assessments"][0]["inference"] = {
        "supported": False,
        "reason": "Совместный механизм не обоснован выбранными экспертными карточками.",
    }
    llm = FakeLLM([{"findings": [idea]}, rejected])
    state = {
        **deepcopy(original),
        "findings": original["expert_cards"],
        "approved_strategy_cards": original["strategy_cards"],
        "requested_strategy_ids": ["I102"],
        "strategy_attempt": 1,
        "recommendations": [r for r in original["recommendations"] if r["id"] == "R1"],
    }
    result = Orchestrator(llm, Tools(), expert_pipeline=True)._strategist(state)
    assert result["strategy_cards"] == original["strategy_cards"]
    assert len(llm.calls) == 2


def test_strategy_review_failure_passes_previous_draft_to_remaining_attempt():
    from agent.llm import CompletionError

    class ReviewFailsOnce(FakeLLM):
        failed = False

        def complete(self, system, payload):
            if "expert_cards" in payload and "findings" in payload and not self.failed:
                self.failed = True
                raise CompletionError("Ответ ревью не завершён")
            return super().complete(system, payload)

    llm = ReviewFailsOnce(
        [
            RESEARCH,
            CARD,
            review(["I1"]),
            {"findings": [strategy()]},
            {"findings": [strategy()]},
            review(["I101"]),
        ]
    )
    # Без общего лимита: тест о повторной попытке стратега, а не о бюджете токенов.
    result = Orchestrator(
        llm, Tools(), expert_pipeline=True, partial_on_model_error=True, max_total_tokens=None
    ).run("U_1")
    attempts = [
        payload
        for _, payload in llm.calls
        if "candidate_ids" in payload and "findings" not in payload
    ]
    assert len(attempts) == 2
    assert attempts[1]["previous_draft"][0]["id"] == "I101"
    assert "не завершён" in " ".join(attempts[1]["review"])
    assert len(result["strategy_cards"]) == 1
    assert result["status"] == "completed"


@pytest.mark.parametrize("exception", [TimeoutError, ValueError, KeyError, RuntimeError])
@pytest.mark.parametrize("stage", ["strategist", "strategy_reviewer"])
def test_strategy_stage_exceptions_preserve_approved_experts(exception, stage):
    class FailingLLM(FakeLLM):
        def complete(self, system, payload):
            role = "strategy_reviewer" if "findings" in payload else "strategist"
            if "expert_cards" in payload and role == stage:
                raise exception("sensitive-provider-detail")
            return super().complete(system, payload)

    llm = FailingLLM(
        [RESEARCH, CARD, review(["I1"]), {"findings": [strategy()]}, {"findings": [strategy()]}]
    )
    result = Orchestrator(llm, Tools(), expert_pipeline=True, partial_on_model_error=True).run(
        "U_1"
    )
    assert result["expert_cards"][0]["grounding"]["draft"] == CARD
    assert result["strategy_cards"] == []
    assert result["status"] == "partial"
    assert "sensitive-provider-detail" not in str(result)
    assert result["trace"][-1]["exception_type"] == exception.__name__


def test_expert_graph_can_repair_rejected_cards_before_strategy():
    runner = Orchestrator(FakeLLM([]), Tools(), expert_pipeline=True)
    graph = runner.graph.get_graph()
    targets = {edge.target for edge in graph.edges if edge.source == "reviewer"}
    assert {"analyst", "strategist"} <= targets


@pytest.mark.parametrize("exception", [TimeoutError, ValueError, KeyError, RuntimeError])
def test_failed_event_does_not_discard_other_approved_events(exception):
    fact2 = {**deepcopy(RESEARCH["facts"][0]), "id": "F2"}
    fact2["evidence"] = [{"source_id": "a2", "quote": SOURCE["title"]}]
    verdict = review(["I2"])
    verdict["approved_fact_ids"] = ["F1", "F2"]

    class FailingLLM(FakeLLM):
        def complete(self, system, payload):
            if payload.get("event_id") == "I1":
                raise exception("sensitive-provider-detail")
            return super().complete(system, payload)

    llm = FailingLLM(
        [
            {"facts": RESEARCH["facts"] + [fact2]},
            {**CARD, "id": "I2", "fact_ids": ["F2"]},
            verdict,
            {"findings": []},
        ]
    )
    result = Orchestrator(
        llm,
        Tools(sources=[SOURCE, {**SOURCE, "source_id": "a2", "cluster_id": "c2"}]),
        expert_pipeline=True,
        partial_on_model_error=True,
    ).run("U_1")
    assert [c["id"] for c in result["expert_cards"]] == ["I2"]
    assert result["status"] == "completed"
    assert result["coverage"]["uninterpreted_fact_ids"] == []
    assert result["coverage"]["excluded_fact_ids"] == ["F1"]
    assert result["coverage"]["failed_stages"] == []
    assert "sensitive-provider-detail" not in str(result)


def test_research_exception_returns_a_controlled_report_without_reentering_generation():
    class FailingLLM(FakeLLM):
        def complete(self, system, payload):
            self.calls.append(payload)
            raise RuntimeError("sensitive-provider-detail")

    llm = FailingLLM([])
    result = Orchestrator(llm, Tools(), expert_pipeline=True, partial_on_model_error=True).run(
        "U_1"
    )
    assert result["status"] == "partial"
    assert result["expert_cards"] == []
    assert len(llm.calls) == 1
    assert result["coverage"]["failed_stages"] == ["researcher"]
    assert "sensitive-provider-detail" not in str(result)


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


def test_repair_rechecks_only_rejected_card_and_preserves_approved_card():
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
    second = review(["I2"])
    second["approved_fact_ids"] = ["F2"]
    second["assessments"][0]["inference"]["supported"] = False

    class CountReviews(FakeLLM):
        reviews = 0

        def complete(self, system, payload):
            if "review_scope" in payload:
                self.reviews += 1
            return super().complete(system, payload)

    llm = CountReviews(
        [
            {"facts": RESEARCH["facts"] + [fact2]},
            CARD,
            card2,
            rejected,
            card2,
            second,
            {"findings": []},
        ]
    )
    result = Orchestrator(
        llm, Tools(sources=[SOURCE, source2]), expert_pipeline=True, partial_on_model_error=True
    ).run("U_1")
    assert [card["id"] for card in result["expert_cards"]] == ["I1"]
    assert result["expert_cards"][0]["grounding"]["draft"] == CARD
    assert result["status"] == "completed"
    assert result["coverage"]["excluded_fact_ids"] == ["F2"]
    assert llm.reviews == 2
    news_calls = [p for _, p in llm.calls if p.get("event_id")]
    assert [p["event_id"] for p in news_calls] == ["I1", "I2", "I2"]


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

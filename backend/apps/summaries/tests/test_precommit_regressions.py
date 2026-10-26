from copy import deepcopy

import pytest

from agent.grounding import grounding_integrity
from agent.llm import AgentError, Completion
from agent.orchestrator import Orchestrator
from agent.tests.test_expert_workflow import Tools
from agent.tests.test_orchestrator import FakeLLM
from apps.summaries.infrastructure.followup import answer_question, rate_scenario
from apps.summaries.tests.test_followup import DRAFT, Progress, question


@pytest.mark.parametrize(
    "statement",
    [
        "ЦБ не повысил ключевую ставку до 20%.",
        "Если бы ЦБ повысил ключевую ставку до 20%, кредитование подорожало бы.",
    ],
)
def test_negated_or_hypothetical_decision_cannot_be_rate_baseline(statement):
    report = {
        "as_of": "2026-10-24",
        "facts": [{"id": "F1", "statement": statement, "evidence": []}],
    }
    assert rate_scenario("А если ключевая ставка будет 22%?", report) is None


def test_new_article_repeating_old_decision_does_not_replace_newer_decision():
    report = {
        "as_of": "2026-10-24",
        "sources": [
            {"source_id": "old", "published_at": "2026-10-24"},
            {"source_id": "new", "published_at": "2026-10-23"},
        ],
        "facts": [
            {
                "id": "F1",
                "statement": "25 июля 2026 года ЦБ оставил ключевую ставку на уровне 20%.",
                "evidence": [{"source_id": "old"}],
            },
            {
                "id": "F2",
                "statement": "23 октября 2026 года ЦБ оставил ключевую ставку на уровне 14%.",
                "evidence": [{"source_id": "new"}],
            },
        ],
    }
    assert rate_scenario("А если ключевая ставка будет 22%?", report)["baseline_percent"] == "14"


def test_future_availability_cannot_be_hidden_by_earlier_publication_date():
    report = {
        "pipeline": "grounded",
        "as_of": "2026-10-24",
        "bank_sources": [
            {
                "published_at": "2026-09-01",
                "available_at": "2026-11-01",
            }
        ],
    }
    assert "bank_sources: future_material" in grounding_integrity(report)


def test_contradictory_positive_review_does_not_publish_answer():
    review = {"approved": True, "issues": ["Не подтверждено условие кредитного договора."]}
    runner = Orchestrator(FakeLLM([DRAFT, review] * 3), Tools())
    with pytest.raises(AgentError):
        answer_question(runner, question(), Progress())


def test_repair_gets_exact_previous_draft_instead_of_only_remarks():
    llm = FakeLLM(
        [
            DRAFT,
            {"approved": False, "issues": ["Уточни условие."]},
            DRAFT,
            {"approved": True, "issues": []},
        ]
    )
    answer_question(Orchestrator(llm, Tools()), question(), Progress())
    assert llm.calls[2][1]["previous_draft"] == deepcopy(DRAFT)


def test_percent_from_question_cannot_authorize_invented_money_amount():
    bad = {
        **DRAFT,
        "answer": "В сценарии 22% компания потеряет 22 млн рублей из-за роста стоимости кредита.",
    }

    class ApprovingReviewer(FakeLLM):
        def complete(self, system, payload):
            self.calls.append((system, deepcopy(payload)))
            return Completion(
                {"approved": True, "issues": []} if "draft" in payload else deepcopy(bad)
            )

    llm = ApprovingReviewer([])
    with pytest.raises(AgentError):
        answer_question(Orchestrator(llm, Tools()), question(), Progress())
    assert len(llm.calls) == 3
    assert all("draft" not in payload for _, payload in llm.calls)


def test_cited_company_revenue_can_be_rounded_without_losing_unit_validation():
    q = question()
    company = deepcopy(q.summary["expert_analysis"]["company"])
    company["revenue"] = 16460000000
    company["company_evidence"]["revenue"] = {"value": 16460000000, "unit": "RUB"}
    q.summary["expert_analysis"]["company"] = company
    draft = {
        **DRAFT,
        "answer": "Выручка компании по предоставленному профилю составляет 16,46 млрд рублей.",
        "company_fields": ["revenue"],
    }

    class RevenueAnswer(FakeLLM):
        def complete(self, system, payload):
            self.calls.append((system, deepcopy(payload)))
            return Completion(
                {"approved": True, "issues": []} if "draft" in payload else deepcopy(draft)
            )

    reply = answer_question(Orchestrator(RevenueAnswer([]), Tools()), q, Progress())
    assert "16,46 млрд" in reply["text"]


@pytest.mark.parametrize(
    "quote", ["Курс ближе к ₽90 в первом квартале 2027 года.", "Курс евро — ₽90,2429."]
)
def test_publisher_ruble_prefix_supports_rounded_ruble_answer(quote):
    from apps.summaries.infrastructure.followup import draft_issues

    q = question()
    q.text = "Какой риск для моей компании сейчас главный?"
    draft = {
        **DRAFT,
        "answer": (
            "По прогнозу из сводки ослабление до 90 рублей за доллар "
            "может повысить стоимость импорта."
        ),
        "fact_ids": ["F3"],
    }
    payload = {
        "facts": [
            {
                "id": "F3",
                "statement": "Ожидается курс ближе к 90 рублям.",
                "evidence": [{"quote": quote}],
            }
        ],
        "bank_sources": [],
        "scenario_math": None,
    }
    assert draft_issues(draft, payload, q.summary["expert_analysis"]["company"], q) == []


def test_ruble_symbol_in_generated_answer_cannot_bypass_money_guard():
    from apps.summaries.infrastructure.followup import draft_issues

    q = question()
    draft = {
        **DRAFT,
        "answer": "Из-за сценария 22% ваша компания потеряет ₽22 при каждой операции.",
    }
    payload = {"facts": [], "bank_sources": [], "scenario_math": None}
    assert draft_issues(draft, payload, q.summary["expert_analysis"]["company"], q)


def test_planning_horizon_and_list_markers_are_not_unsupported_financial_numbers():
    from apps.summaries.infrastructure.followup import draft_issues

    q = question()
    draft = {
        **DRAFT,
        "answer": "При сценарии 22% проверьте: 1) тип ставки; 2) условия рефинансирования.",
        "actions": ["Подготовьте кассовый план на 2–4 недели."],
    }
    payload = {"facts": [], "bank_sources": [], "scenario_math": None}
    assert draft_issues(draft, payload, q.summary["expert_analysis"]["company"], q) == []


def test_numeric_repair_identifies_exact_unsupported_literal():
    from apps.summaries.infrastructure.followup import draft_issues

    q = question()
    draft = {
        **DRAFT,
        "answer": "При ставке 22% компания якобы должна планировать дополнительный платёж 777.",
    }
    payload = {"facts": [], "bank_sources": [], "scenario_math": None}
    issues = draft_issues(draft, payload, q.summary["expert_analysis"]["company"], q)
    assert any("777" in issue for issue in issues)


def test_followup_reviewer_cannot_use_uncited_materials_or_old_conclusions():
    q = question()
    q.summary["expert_analysis"]["bank_sources"] = [
        {"source_id": "BANK_UNCITED", "text": "Старая аналитика банка."}
    ]
    q.summary["expert_analysis"]["facts"] = [
        {"id": "F_UNCITED", "statement": "Непроцитированный факт.", "evidence": []}
    ]
    llm = FakeLLM([DRAFT, {"approved": True, "issues": []}])
    answer_question(Orchestrator(llm, Tools()), q, Progress())
    review_payload = llm.calls[1][1]
    assert review_payload["facts"] == []
    assert review_payload["bank_sources"] == []
    assert "approved_conclusions" not in review_payload


def test_followup_reviewer_sees_which_bank_materials_the_summary_used():
    q = question()
    q.summary["expert_analysis"]["bank_sources"] = [
        {
            "source_id": "B1",
            "title": "Ключевая ставка",
            "published_at": "2026-09-12",
            "page": 3,
            "text": "Текст страницы.",
        },
        {
            "source_id": "B2",
            "title": "Ключевая ставка",
            "published_at": "2026-09-12",
            "page": 5,
            "text": "Другая страница.",
        },
        {
            "source_id": "B3",
            "title": "Рынок золота",
            "date_label": "август 2026",
            "page": 2,
            "text": "Обзор.",
        },
    ]
    llm = FakeLLM([DRAFT, {"approved": True, "issues": []}])
    answer_question(Orchestrator(llm, Tools()), q, Progress())
    review_payload = llm.calls[1][1]
    # Названия, чтобы ответ мог их перечислить, но без текста: позицию банка подтверждает цитата.
    assert review_payload["bank_materials"] == [
        {"title": "Ключевая ставка", "date": "2026-09-12", "pages": [3, 5]},
        {"title": "Рынок золота", "date": "август 2026", "pages": [2]},
    ]
    assert review_payload["bank_sources"] == []


@pytest.mark.parametrize(
    "answer,valid",
    [
        ("Пауза ЦБ означает, что обслуживание действующего кредита не подешевеет.", False),
        (
            "Если ставка привязана к ключевой, обслуживание действующего кредита "
            "может не подешеветь.",
            True,
        ),
    ],
)
def test_unchanged_policy_rate_does_not_establish_existing_loan_price(answer, valid):
    from apps.summaries.infrastructure.followup import draft_issues

    q = question()
    draft = {**DRAFT, "answer": answer}
    payload = {"facts": [], "bank_sources": [], "scenario_math": None}
    issues = draft_issues(draft, payload, q.summary["expert_analysis"]["company"], q)
    assert bool(issues) is not valid


@pytest.mark.parametrize("error_type,expected_calls", [("invalid_json", 2), ("truncated", 1)])
def test_completed_invalid_json_retries_once_but_truncated_response_stays_rejected(
    error_type, expected_calls
):
    from agent.llm import CompletionError, InvalidJSONCompletion
    from agent.orchestrator import IncompleteAnalysis
    from apps.summaries.infrastructure.followup import FollowupAnswer

    class BrokenFirstReply(FakeLLM):
        def complete(self, system, payload):
            self.calls.append((system, deepcopy(payload)))
            if len(self.calls) == 1:
                error = InvalidJSONCompletion if error_type == "invalid_json" else CompletionError
                raise error("Повреждённый ответ")
            return Completion(deepcopy(DRAFT))

    llm = BrokenFirstReply([])
    runner = Orchestrator(llm, Tools(), max_schema_repairs=1)
    trace = []
    payload = {
        "question": question().text,
        "company": question().summary["expert_analysis"]["company"],
        "facts": [],
        "bank_sources": [],
    }
    if error_type == "invalid_json":
        assert runner._step("followup", FollowupAnswer, payload, trace)["answer"] == DRAFT["answer"]
        assert trace[0]["response_retry"] == "invalid_json"
        assert trace[0]["budget_tokens"] > 0
    else:
        with pytest.raises(IncompleteAnalysis):
            runner._step("followup", FollowupAnswer, payload, trace)
    assert len(llm.calls) == expected_calls


def test_invalid_json_recovery_cannot_loop_indefinitely():
    from agent.llm import InvalidJSONCompletion
    from agent.orchestrator import IncompleteAnalysis
    from apps.summaries.infrastructure.followup import FollowupAnswer

    class AlwaysInvalid(FakeLLM):
        def complete(self, system, payload):
            self.calls.append((system, deepcopy(payload)))
            raise InvalidJSONCompletion("Повреждённый JSON")

    llm = AlwaysInvalid([])
    runner = Orchestrator(llm, Tools(), max_schema_repairs=1)
    trace = []
    payload = {
        "question": question().text,
        "company": question().summary["expert_analysis"]["company"],
        "facts": [],
        "bank_sources": [],
    }
    with pytest.raises(IncompleteAnalysis):
        runner._step("followup", FollowupAnswer, payload, trace)
    assert len(llm.calls) == len(trace) == 2

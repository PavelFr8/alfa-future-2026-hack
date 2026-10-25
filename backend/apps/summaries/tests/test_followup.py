from copy import deepcopy
from types import SimpleNamespace

import pytest

from agent.llm import AgentError
from agent.orchestrator import Orchestrator
from agent.tests.test_expert_workflow import COMPANY, Tools
from agent.tests.test_orchestrator import FakeLLM
from apps.summaries.infrastructure.followup import answer_question

DRAFT = {
    "answer": (
        "Если ключевая ставка станет 22%, влияние на ваш кредит "
        "будет зависеть от типа ставки по договору."
    ),
    "implications": [
        "Плавающая ставка может увеличить обслуживание долга; "
        "фиксированная не меняется автоматически."
    ],
    "actions": ["Проверьте формулу ставки и срок рефинансирования в кредитном договоре."],
    "uncertainty": "Без суммы долга, графика и спреда нельзя рассчитать изменение платежей.",
    "fact_ids": [],
    "company_fields": ["has_credit"],
    "bank_evidence": [],
}


class Progress:
    def check_cancelled(self):
        pass

    def step(self, *args, **kwargs):
        pass


def question():
    return SimpleNamespace(
        text="А если ставку ЦБ сделают 22%?",
        history=(),
        summary={
            "expert_analysis": {
                "as_of": "2026-10-24",
                "company": COMPANY,
                "facts": [],
                "findings": [],
                "bank_sources": [],
            }
        },
    )


def test_scenario_answer_uses_actual_question_and_preserves_company_context():
    q = question()
    before = deepcopy(q.summary)
    llm = FakeLLM([DRAFT, {"approved": True, "issues": []}])
    reply = answer_question(Orchestrator(llm, Tools()), q, Progress())
    assert "22%" in reply["text"]
    assert "## Коротко" in reply["text"]
    assert "## Что сделать" in reply["text"]
    assert q.summary == before
    assert llm.calls[0][1]["question"] == q.text
    assert len(llm.calls) == 2


def test_unapproved_answer_is_repaired_once_and_never_copied_to_report():
    llm = FakeLLM(
        [
            DRAFT,
            {"approved": False, "issues": ["Уточни границы сценария."]},
            DRAFT,
            {"approved": True, "issues": []},
        ]
    )
    reply = answer_question(Orchestrator(llm, Tools()), question(), Progress())
    assert "22%" in reply["text"]
    assert llm.calls[2][1]["review"] == ["Уточни границы сценария."]
    assert len(llm.calls) == 4


def test_unknown_company_fact_cannot_be_published():
    bad = {**DRAFT, "company_fields": ["invented_field"]}
    llm = FakeLLM([bad, bad])
    with pytest.raises(AgentError):
        answer_question(Orchestrator(llm, Tools()), question(), Progress())
    assert len(llm.calls) == 1  # Dynamic schema rejects the invented field before review.


def test_rate_delta_is_computed_from_cited_news_not_invented_by_model():
    q = question()
    q.summary["expert_analysis"]["facts"] = [
        {
            "id": "F2",
            "statement": "Банк России оставил ключевую ставку на уровне 14% годовых.",
            "evidence": [{"source_id": "art_123", "quote": "Ключевая ставка на уровне 14%."}],
        }
    ]
    draft = {
        **DRAFT,
        "answer": (
            "Если ставка вырастет с 14% до 22%, разница составит 8 п.п.; "
            "для компании эффект зависит от договора."
        ),
        "fact_ids": ["F2"],
    }
    llm = FakeLLM([draft, {"approved": True, "issues": []}])
    reply = answer_question(Orchestrator(llm, Tools()), q, Progress())
    assert "8 п.п." in reply["text"]
    assert llm.calls[0][1]["scenario_math"]["delta_pp"] == "8"
    assert llm.calls[0][1]["scenario_math"]["baseline_fact_id"] == "F2"


def test_numbers_in_verified_bank_quote_do_not_trigger_false_rejection():
    q = question()
    quote = "В 4К26 мы ориентируемся на нулевой рост потребления в годовом выражении."
    q.summary["expert_analysis"]["bank_sources"] = [
        {
            "source_id": "BANK_TEST",
            "text": quote,
            "published_at": "2026-09-07",
            "page": 1,
        }
    ]
    draft = {
        **DRAFT,
        "uncertainty": (
            "Оценка учитывает прогноз банка на 4К26, а не подтверждённый спад продаж компании."
        ),
        "bank_evidence": [{"source_id": "BANK_TEST", "quote": quote}],
    }
    llm = FakeLLM([draft, {"approved": True, "issues": []}])
    reply = answer_question(Orchestrator(llm, Tools()), q, Progress())
    assert quote in reply["text"]
    assert len(llm.calls) == 2


def test_non_policy_rate_is_not_mistaken_for_central_bank_scenario():
    from apps.summaries.infrastructure.followup import rate_scenario

    report = question().summary["expert_analysis"]
    assert rate_scenario("А если ставка доставки вырастет на 22%?", report) is None
    assert rate_scenario("А если ключевая ставка с 10% вырастет до 22%?", report) is None

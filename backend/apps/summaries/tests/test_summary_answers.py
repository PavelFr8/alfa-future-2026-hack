from types import SimpleNamespace

from agent.orchestrator import Orchestrator
from agent.tests.test_expert_workflow import COMPANY, Tools
from agent.tests.test_orchestrator import FakeLLM
from apps.summaries.infrastructure.followup import answer_question
from apps.summaries.infrastructure.summary_answers import CHECKED, answer_from_summary
from apps.summaries.tests.test_followup import Progress


def card(identifier, takeaway, decision, *, quote=None, fact_ids=()):
    evidence = [{"quote": quote, "source_id": "BANK_GOLD_P3"}] if quote else []
    return {
        "id": identifier,
        "grounding": {
            "draft": {
                "client_takeaway": takeaway,
                "decision": decision,
                "verification": f"Проверка: {decision.lower()}",
                "bank_evidence": evidence,
                "fact_ids": list(fact_ids),
            }
        },
    }


def summary(*, risks=True):
    findings = [
        card(
            "I101",
            "Цена золота и налог действуют в разные стороны.",
            "Построить матрицу сценариев",
            quote="золото остается в сильной позиции",
            fact_ids=["F1"],
        ),
        card("I102", "Рост ставки дорожает новый долг.", "Сверить условия кредитов"),
        card("I103", "Сделки в регионе открывают покупку активов.", "Оценить лицензии"),
    ]
    return {
        "risks": [{"id": "I101"}, {"id": "I102"}] if risks else [],
        "opportunities": [{"id": "I103"}],
        "expert_analysis": {
            "company": COMPANY,
            "findings": findings,
            "facts": [{"id": "F1", "evidence": [{"source_id": "ART_1"}]}],
            "bank_sources": [
                {
                    "source_id": "BANK_GOLD_P3",
                    "title": "Обзор рынка золота",
                    "page": 3,
                    "date_label": "Обзор за август 2026",
                }
            ],
        },
    }


def test_main_risk_comes_from_the_first_approved_risk_with_its_bank_quote_and_sources():
    text = answer_from_summary("Какой риск для моей компании сейчас главный?", summary())

    assert text.startswith("## Коротко\n\nЦена золота и налог действуют в разные стороны.")
    assert "- Построить матрицу сценариев" in text
    assert (
        "«золото остается в сильной позиции» — Обзор за август 2026, стр. 3. [BANK_GOLD_P3]" in text
    )
    assert "[ART_1]" in text
    assert text.endswith(CHECKED)


def test_without_risks_the_main_point_is_the_opportunity():
    text = answer_from_summary("какой риск для моей компании сейчас главный", summary(risks=False))

    assert "Подтверждённых рисков в сводке нет" in text
    assert "Сделки в регионе открывают покупку активов." in text


def test_first_actions_follow_the_summary_order():
    text = answer_from_summary("Какие действия стоит сделать в первую очередь?", summary())

    assert "В первую очередь: Построить матрицу сценариев" in text
    assert text.index("- Сверить условия кредитов") < text.index("- Оценить лицензии")


def test_bank_analytics_lists_only_materials_quoted_by_approved_conclusions():
    text = answer_from_summary("На какую аналитику Альфа-Банка опираются выводы?", summary())

    assert "опираются на материалы Альфа-Банка: Обзор рынка золота." in text
    assert text.count("[BANK_GOLD_P3]") == 1


def test_bank_analytics_says_so_when_no_conclusion_quotes_the_bank():
    plain = summary()
    plain["expert_analysis"]["findings"][0]["grounding"]["draft"]["bank_evidence"] = []

    text = answer_from_summary("На какую аналитику Альфа-Банка опираются выводы?", plain)

    assert "не опираются на аналитику Альфа-Банка" in text
    assert "## Аналитика Альфа-Банка" not in text


def test_other_questions_and_empty_summaries_go_to_the_agent():
    assert answer_from_summary("А если ставку ЦБ сделают 22%?", summary()) is None
    assert answer_from_summary("Какой риск для моей компании сейчас главный?", {}) is None


def test_suggested_question_is_answered_without_calling_the_model():
    question = SimpleNamespace(
        text="Какой риск для моей компании сейчас главный?", history=(), summary=summary()
    )
    llm = FakeLLM([])

    reply = answer_question(Orchestrator(llm, Tools()), question, Progress())

    assert "Построить матрицу сценариев" in reply["text"]
    assert llm.calls == []

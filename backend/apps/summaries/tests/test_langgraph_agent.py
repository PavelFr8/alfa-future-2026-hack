"""ИИ-агент поверх графа из backend/agent: настоящий граф, вместо шлюза LLM — сценарий ответов."""

import uuid
from contextlib import contextmanager
from copy import deepcopy
from datetime import UTC, date, datetime

import pytest

from agent.llm import AgentError, Completion
from agent.orchestrator import Orchestrator
from apps.accounts.models import Role
from apps.news.tests.fakes import InlineExecutor
from apps.summaries.application.brief import Brief, BriefArticle, BriefEvent, BriefTopic
from apps.summaries.application.runs import snapshot
from apps.summaries.container import _summary_agent, build_runner
from apps.summaries.infrastructure import langgraph_agent
from apps.summaries.infrastructure.draft_agent import DraftAgent
from apps.summaries.infrastructure.langgraph_agent import LangGraphAgent
from apps.summaries.models import Summary

pytestmark = pytest.mark.django_db

NOW = datetime(2026, 10, 21, 12, 0, tzinfo=UTC)
KEY_RATE = BriefTopic("macro:key_rate", "Ключевая ставка ЦБ", "macro", 0.9, ("Есть кредит",))
RATE_TITLE = "ЦБ повысил ключевую ставку до 18% годовых"
RATE_TEXT = "Совет директоров Банка России повысил ключевую ставку. Кредиты для бизнеса подорожают."
SECTIONS = ("summary", "company_assessment", "payment_assessment", "news_assessment", "action_plan")

PLAN = {"focus": "Проверить, как ставка скажется на стоимости кредитов", "keywords": []}
RESEARCH = {
    "facts": [
        {
            "id": "F1",
            "statement": "Банк России повысил ключевую ставку",
            "evidence": [{"source_id": "art_rate", "quote": RATE_TITLE}],
        }
    ]
}
ADVICE = {
    "recommendations": [
        {
            "id": "R1",
            "action": "Пересчитать платежи по кредитам",
            "rationale": "Ставка определяет стоимость долга",
            "finding_ids": ["I1"],
        }
    ]
}
APPROVED = {
    "approved_fact_ids": ["F1"],
    "approved_finding_ids": ["I1"],
    "approved_recommendation_ids": ["R1"],
    "issues": [],
}
REJECTED = {**APPROVED, "approved_finding_ids": [], "issues": ["Связь с кредитом не объяснена"]}
NARRATIVE = {
    key: {
        "text": "Решение регулятора делает заёмные деньги дороже, и компании с кредитом "
        "стоит заранее пересчитать платежи.",
        "references": ["I1"],
    }
    for key in SECTIONS
}
ALL_SECTIONS = {"approved_sections": list(SECTIONS), "issues": []}


def analysis(payload: dict) -> dict:
    """Вывод аналитика ссылается на признак компании, который граф ему передал."""
    field = next(iter(payload["company"]["company_evidence"]))
    return {
        "findings": [
            {
                "id": "I1",
                "kind": "risk",
                "explanation": "Кредиты компании могут подорожать",
                "fact_ids": ["F1"],
                "company_fields": [field],
            }
        ]
    }


class ScriptedLLM:
    """Отвечает по сценарию; ответ-функция строится по тому, что граф передал на этапе."""

    model = "test-model"

    def __init__(self, replies: list) -> None:
        self.replies = iter(replies)

    def complete(self, system: str, payload: dict) -> Completion:
        reply = next(self.replies)
        data = reply(payload) if callable(reply) else deepcopy(reply)
        return Completion(data, {"total_tokens": 10})


class RecordingProgress:
    def __init__(self) -> None:
        self.steps: list[dict] = []

    def step(self, step_id, status, title, detail="", **extra) -> None:
        self.steps.append({"id": step_id, "status": status, "title": title, **extra})

    def check_cancelled(self) -> None:
        pass

    def final(self) -> dict[str, dict]:
        """Последнее состояние каждого шага — как его видит клиент."""
        return {step["id"]: step for step in self.steps}


@pytest.fixture
def gateway(monkeypatch):
    """Шлюз LLM по сценарию вместо настоящего, остальные настройки графа — как в analysis_runner."""

    def use(*replies):
        @contextmanager
        def runner():
            yield Orchestrator(ScriptedLLM(list(replies)), None, max_schema_repairs=0)

        monkeypatch.setattr(langgraph_agent, "analysis_runner", runner)

    return use


def brief() -> Brief:
    article = BriefArticle("art_rate", RATE_TITLE, "Интерфакс", "interfax.ru", "https://x.ru", NOW)
    rate = BriefEvent("rate", RATE_TITLE, "", RATE_TEXT, NOW, (KEY_RATE.id,), 1.0, (article,))
    return Brief(
        company_id="U_1",
        company_title="Оптовая торговля напитками",
        industry="Торговля оптовая напитками",
        region="Москва",
        role=Role.CFO,
        role_title=Role.CFO.label,
        period_from=date(2026, 9, 21),
        period_to=date(2026, 10, 21),
        topics=(KEY_RATE,),
        events=(rate,),
    )


def test_stages_of_the_graph_become_steps_and_its_report_becomes_summary(gateway, sample_companies):
    gateway(PLAN, RESEARCH, analysis, ADVICE, APPROVED, NARRATIVE, ALL_SECTIONS)
    progress = RecordingProgress()

    summary = LangGraphAgent().write_summary(brief(), progress)

    steps = progress.final()
    assert list(steps) == ["plan", "facts", "impact", "advice", "review", "report", "report_check"]
    assert {step["status"] for step in steps.values()} == {"done"}
    assert steps["facts"]["items"] == [{"label": "Банк России повысил ключевую ставку"}]
    assert summary["risks"] == [
        {
            "title": "Стоимость заёмных денег",
            "description": "Кредиты компании могут подорожать",
            "event_ids": ["rate"],
            "action": "Пересчитать платежи по кредитам",
        }
    ]
    assert summary["highlights"] == [
        {"text": "Банк России повысил ключевую ставку", "impact": "risk", "event_ids": ["rate"]}
    ]
    assert summary["events"][0]["why_it_matters"] == "Кредиты компании могут подорожать"
    assert summary["actions"] == [
        {"title": "Пересчитать платежи по кредитам", "event_ids": ["rate"]}
    ]
    assert summary["overview"] == NARRATIVE["summary"]["text"]
    assert summary["title"] == "Оптовая торговля напитками: 1 риск и 0 возможностей"
    assert "generator" not in summary


def test_after_reviewer_remarks_second_round_is_shown_as_new_steps(gateway, sample_companies):
    first_round = (RESEARCH, analysis, ADVICE, REJECTED)
    second_round = (RESEARCH, analysis, ADVICE, APPROVED)
    gateway(PLAN, *first_round, *second_round, NARRATIVE, ALL_SECTIONS)
    progress = RecordingProgress()

    summary = LangGraphAgent().write_summary(brief(), progress)

    steps = progress.final()
    assert steps["review"]["status"] == "warning"
    assert steps["review"]["items"] == [{"label": "Связь с кредитом не объяснена"}]
    assert steps["facts-2"]["title"] == "Выделен 1 факт"
    assert steps["review-2"]["status"] == "done"
    assert len(summary["risks"]) == 1


def test_editor_rejection_leaves_summary_without_overview(gateway, sample_companies):
    rejected = {"approved_sections": [], "issues": ["summary: нет связи с выводами"]}
    gateway(PLAN, RESEARCH, analysis, ADVICE, APPROVED, NARRATIVE, rejected)
    progress = RecordingProgress()

    summary = LangGraphAgent().write_summary(brief(), progress)

    assert summary["overview"] == ""
    assert progress.final()["report_check"]["status"] == "warning"
    assert summary["risks"]


def test_without_confirmed_facts_the_draft_agent_writes_summary(gateway, sample_companies):
    narrative = {key: {**NARRATIVE[key], "references": ["D:scope"]} for key in SECTIONS}
    gateway(PLAN, {"facts": []}, narrative, ALL_SECTIONS)
    progress = RecordingProgress()

    summary = LangGraphAgent().write_summary(brief(), progress)

    assert summary["generator"] == "draft"
    assert progress.final()["facts"]["status"] == "warning"
    assert progress.final()["agent"]["title"] == "ИИ-агент не нашёл подтверждённых фактов"
    assert summary["events"][0]["id"] == "rate"


def test_unavailable_gateway_hands_summary_to_the_draft_agent(monkeypatch, sample_companies):
    @contextmanager
    def unconfigured():
        raise AgentError("Задайте LLM_API_KEY в окружении.")
        yield

    monkeypatch.setattr(langgraph_agent, "analysis_runner", unconfigured)
    progress = RecordingProgress()

    summary = LangGraphAgent().write_summary(brief(), progress)

    assert summary["generator"] == "draft"
    assert progress.final()["agent"]["status"] == "warning"


def test_unexpected_failure_of_a_stage_does_not_leave_it_running(gateway, sample_companies, caplog):
    def broken(payload):
        raise RuntimeError("шлюз ответил не по протоколу")

    gateway(PLAN, broken)
    progress = RecordingProgress()

    summary = LangGraphAgent().write_summary(brief(), progress)

    assert progress.final()["facts"]["status"] == "warning"
    assert summary["generator"] == "draft"
    assert "Этап графа facts не удался: шлюз ответил не по протоколу" in caplog.text


def test_llm_key_switches_the_service_to_the_ai_agent(monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    assert isinstance(_summary_agent(), DraftAgent)

    monkeypatch.setenv("LLM_API_KEY", "test-key")
    assert isinstance(_summary_agent(), LangGraphAgent)


def summary_service(news) -> object:
    return build_runner(
        parser=news,
        agent=LangGraphAgent(),
        executor=InlineExecutor(),
        step_executor=InlineExecutor(),
    )


def cite_first_source(payload: dict) -> dict:
    source = payload["sources"][0]
    evidence = [{"source_id": source["source_id"], "quote": source["title"]}]
    return {"facts": [{"id": "F1", "statement": source["title"], "evidence": evidence}]}


def test_summary_service_cites_articles_the_graph_relied_on(
    gateway, news, client_user, company_news
):
    gateway(PLAN, cite_first_source, analysis, ADVICE, APPROVED, NARRATIVE, ALL_SECTIONS)

    run = summary_service(news).start_summary(client_user, uuid.uuid4())
    run.refresh_from_db()
    result = Summary.objects.get(pk=run.summary_id).result

    assert result["generator"] == "langgraph"
    assert result["overview"] == NARRATIVE["summary"]["text"]
    assert len(result["risks"]) == 1
    cited = result["events"][0]["article_ids"]
    assert {source["id"] for source in result["sources"]} >= set(cited)
    assert [step["id"] for step in snapshot(run)["steps"]][-1] == "check"


def test_summary_written_by_the_draft_agent_is_marked_as_draft(
    gateway, news, client_user, company_news
):
    gateway(PLAN, {"facts": []}, NARRATIVE, ALL_SECTIONS)

    run = summary_service(news).start_summary(client_user, uuid.uuid4())
    result = Summary.objects.get(pk=run.summary_id).result

    assert result["generator"] == "draft"
    assert result["overview"] == ""

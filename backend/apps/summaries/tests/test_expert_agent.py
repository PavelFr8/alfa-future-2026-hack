from copy import deepcopy
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from agent.orchestrator import Orchestrator
from agent.tests.test_expert_workflow import CARD, Tools, review, strategy
from agent.tests.test_orchestrator import RESEARCH, FakeLLM
from apps.summaries.application.checks import keep_supported
from apps.summaries.infrastructure.expert_agent import BriefTools, ExpertAgent, summary_payload


@pytest.fixture
def expert_report():
    llm = FakeLLM([RESEARCH, CARD, review(["I1"]), {"findings": [strategy()]}, review(["I101"])])
    return Orchestrator(llm, Tools(), grounded=True, expert_pipeline=True, publish_report=True).run(
        "U_1"
    )


def test_summary_adapter_preserves_approved_cards_and_lineage(expert_report):
    source = expert_report["sources"][0]
    brief = SimpleNamespace(
        company_title="Компания",
        events=(
            SimpleNamespace(
                id="event1",
                title=source["title"],
                published_at=datetime.now(UTC),
                articles=(SimpleNamespace(id=source["source_id"]),),
            ),
        ),
    )
    before = deepcopy(expert_report)
    result = summary_payload(expert_report, brief)
    checked = keep_supported(result, brief)
    assert checked.dropped == 0
    assert result["expert_analysis"] == before == expert_report
    assert (
        checked.content["events"][0]["why_it_matters"]
        == expert_report["expert_cards"][0]["explanation"]
    )
    assert (
        checked.content["opportunities"][0]["description"]
        == expert_report["strategy_cards"][0]["explanation"]
    )


def test_brief_tools_do_not_research_different_news():
    article = SimpleNamespace(id="art_123", url="https://example.org", publisher="Источник")
    event = SimpleNamespace(
        id="cluster1",
        articles=(article,),
        text="Полный текст новости",
        lead="Анонс",
        title="Событие",
        published_at=datetime.now(UTC),
        topic_ids=(),
    )
    result = BriefTools(SimpleNamespace(events=(event,))).collect({"id": "U_1"}, 1, [])
    assert result.sources[0]["text"] == event.text
    assert result.sources[0]["source_id"] == article.id
    assert result.sources[0]["cluster_id"] == event.id


def test_followup_returns_approved_text_without_rewriting(expert_report):
    class Progress:
        def check_cancelled(self):
            pass

        def step(self, *args, **kwargs):
            pass

    result = ExpertAgent().answer(
        SimpleNamespace(text="стоимость", summary={"expert_analysis": expert_report}),
        None,
        Progress(),
    )
    assert expert_report["expert_cards"][0]["explanation"] in result["text"]


def test_expert_adapter_runs_full_graph_without_final_rewrite(monkeypatch):
    from contextlib import contextmanager

    from agent.tests.test_expert_workflow import COMPANY
    from agent.tests.test_orchestrator import TITLE
    from apps.summaries.infrastructure import expert_agent

    llm = FakeLLM([RESEARCH, CARD, review(["I1"]), {"findings": [strategy()]}, review(["I101"])])
    runner = Orchestrator(llm, Tools(), grounded=True, expert_pipeline=True)

    @contextmanager
    def factory():
        yield runner

    class Progress:
        def __init__(self):
            self.steps = []

        def check_cancelled(self):
            pass

        def step(self, *args, **kwargs):
            self.steps.append(args)

    monkeypatch.setattr(expert_agent, "analysis_runner", factory)
    monkeypatch.setattr(BriefTools, "company", lambda self, company_id: deepcopy(COMPANY))
    monkeypatch.setattr(expert_agent, "load_bank_materials", lambda: [])
    event = SimpleNamespace(
        id="c1",
        title=TITLE,
        text=TITLE,
        lead="",
        published_at=datetime(2026, 10, 22, tzinfo=UTC),
        topic_ids=(),
        articles=(SimpleNamespace(id="a1", url="https://example.org", publisher="СМИ"),),
    )
    brief = SimpleNamespace(company_id="U_1", company_title="Компания", events=(event,))
    progress = Progress()
    result = ExpertAgent().write_summary(brief, progress)
    assert result["expert_analysis"]["expert_cards"][0]["grounding"]["draft"] == CARD
    assert result["expert_analysis"]["final_report"]["editorial_status"] == "canonical_cards"
    assert result["expert_sections"]
    assert len(llm.calls) == 5
    assert progress.steps[-1][1] == "done"

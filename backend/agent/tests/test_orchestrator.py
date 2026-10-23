from copy import deepcopy

import pytest

from agent.llm import AgentError, Completion
from agent.orchestrator import Orchestrator
from agent.tools.company_news import ResearchContext

TITLE = "Центральный банк сохранил ключевую ставку без изменения"
COMPANY = {"id": "U_1", "okved_name": "Производство", "has_credit": True}
SOURCE = {
    "source_id": "a1",
    "cluster_id": "c1",
    "title": TITLE,
    "text": "",
    "url": "https://example.org/news",
    "published_at": "2026-10-22T00:00:00Z",
}
PLAN = {"focus": "Стоимость заимствований", "keywords": []}
RESEARCH = {
    "facts": [{"id": "F1", "statement": TITLE, "evidence": [{"source_id": "a1", "quote": TITLE}]}]
}
ANALYSIS = {
    "findings": [
        {
            "id": "I1",
            "kind": "risk",
            "explanation": "Стоимость может остаться высокой",
            "fact_ids": ["F1"],
            "company_fields": ["has_credit"],
        }
    ]
}
ADVICE = {
    "recommendations": [
        {
            "id": "R1",
            "action": "Проверить условия кредитов",
            "rationale": "Уточнить чувствительность к ставке",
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


class FakeLLM:
    model = "test-model"

    def __init__(self, outputs):
        self.outputs = iter(deepcopy(outputs))
        self.calls = []

    def complete(self, system, payload):
        self.calls.append((system, deepcopy(payload)))
        return Completion(next(self.outputs), {"total_tokens": 10})


class FakeTools:
    def __init__(self, sources=None, limitations=None):
        self.sources = [SOURCE] if sources is None else sources
        self.limitations = [] if limitations is None else limitations

    def company(self, company_id):
        return COMPANY

    def collect(self, company, limit, keywords):
        self.request = (company, limit, keywords)
        return ResearchContext(company, self.sources, self.limitations)


def test_report_preserves_evidence_and_profile_links():
    llm = FakeLLM([PLAN, RESEARCH, ANALYSIS, ADVICE, APPROVED])
    tools = FakeTools()
    report = Orchestrator(llm, tools).run("U_1")
    assert report["facts"][0]["statement"] == RESEARCH["facts"][0]["statement"]
    assert report["findings"][0]["explanation"] == ANALYSIS["findings"][0]["explanation"]
    assert report["recommendations"] == ADVICE["recommendations"]
    assert report["sources"] == [SOURCE]
    assert report["status"] == "completed"  # подмена без ограничений
    assert [t["role"] for t in report["trace"]] == [
        "planner",
        "researcher",
        "analyst",
        "advisor",
        "reviewer",
    ]
    assert report["trace"][0]["usage"] == {"total_tokens": 10}
    assert tools.request == (COMPANY, 10, [])


@pytest.mark.parametrize("change", ["source", "quote", "duplicate", "unknown_field"])
def test_rejects_fabricated_evidence_and_invalid_contract(change):
    research = deepcopy(RESEARCH)
    if change == "source":
        research["facts"][0]["evidence"][0]["source_id"] = "invented"
    elif change == "quote":
        research["facts"][0]["evidence"][0]["quote"] = "Центральный банк резко снизил ставку"
    elif change == "duplicate":
        research["facts"] *= 2
    else:
        research["execute"] = "command"
    llm = FakeLLM([PLAN, research])
    with pytest.raises(AgentError):
        Orchestrator(llm, FakeTools()).run("U_1")
    assert len(llm.calls) == 2


@pytest.mark.parametrize(
    "field,value", [("fact_ids", ["invented"]), ("company_fields", ["market_share"])]
)
def test_rejects_unknown_fact_or_company_field(field, value):
    analysis = deepcopy(ANALYSIS)
    analysis["findings"][0][field] = value
    with pytest.raises(AgentError):
        Orchestrator(FakeLLM([PLAN, RESEARCH, analysis]), FakeTools()).run("U_1")


def test_review_retries_once_and_removes_dependent_outputs():
    rejected = {**APPROVED, "approved_fact_ids": [], "issues": ["Факт не подтверждён"]}
    llm = FakeLLM(
        [PLAN, RESEARCH, ANALYSIS, ADVICE, rejected, RESEARCH, ANALYSIS, ADVICE, rejected]
    )
    report = Orchestrator(llm, FakeTools()).run("U_1")
    assert len(llm.calls) == 9
    assert llm.calls[5][1]["review"] == rejected
    assert report["facts"] == report["findings"] == report["recommendations"] == []
    assert "Факт не подтверждён" in report["limitations"]


def test_empty_search_skips_analysis_calls():
    llm = FakeLLM([PLAN])
    report = Orchestrator(llm, FakeTools(sources=[])).run("U_1")
    assert len(llm.calls) == 1
    assert report["facts"] == report["findings"] == report["recommendations"] == []
    assert report["limitations"]


def test_partial_search_is_visible_in_report():
    report = Orchestrator(
        FakeLLM([PLAN, RESEARCH, ANALYSIS, ADVICE, APPROVED]),
        FakeTools(limitations=["Поиск неполный"]),
    ).run("U_1")
    assert "Поиск неполный" in report["limitations"]


def test_review_cannot_introduce_new_ids():
    review = {**APPROVED, "approved_fact_ids": ["F999"]}
    with pytest.raises(AgentError):
        Orchestrator(FakeLLM([PLAN, RESEARCH, ANALYSIS, ADVICE, review]), FakeTools()).run("U_1")


def test_unknown_company_value_cannot_support_finding():
    class IncompleteTools(FakeTools):
        def company(self, company_id):
            return {**COMPANY, "revenue": None}

    analysis = deepcopy(ANALYSIS)
    analysis["findings"][0]["company_fields"] = ["revenue"]
    with pytest.raises(AgentError):
        Orchestrator(FakeLLM([PLAN, RESEARCH, analysis]), IncompleteTools()).run("U_1")


@pytest.mark.parametrize("limit", [0, 21])
def test_limit_checked_before_llm(limit):
    llm = FakeLLM([])
    with pytest.raises(AgentError):
        Orchestrator(llm, FakeTools()).run("U_1", limit=limit)
    assert not llm.calls


def test_budget_rejects_request_before_spending_tokens():
    llm = FakeLLM([PLAN])
    with pytest.raises(AgentError, match="бюджет"):
        Orchestrator(llm, FakeTools(), max_total_tokens=1).run("U_1")
    assert not llm.calls


def test_reused_graph_does_not_leak_previous_run_state():
    llm = FakeLLM([PLAN, PLAN])
    graph = Orchestrator(llm, FakeTools(sources=[]))
    first = graph.run("U_1")
    second = graph.run("U_1")
    assert len(first["trace"]) == len(second["trace"]) == 1
    assert first["run_id"] != second["run_id"]


def test_planner_receives_exact_keyword_limit_and_contract_error_names():
    llm = FakeLLM([{"focus": "Проверка", "keywords": ["one", "two", "three", "four"]}])
    with pytest.raises(AgentError, match="planner.*keywords"):
        Orchestrator(llm, FakeTools()).run("U_1")
    assert '"maxItems": 3' in llm.calls[0][0]


def test_long_planner_focus_is_capped_without_another_paid_call():
    llm = FakeLLM([{"focus": "План " * 600, "keywords": []}])
    report = Orchestrator(llm, FakeTools(sources=[])).run("U_1")
    assert len(report["plan"]["focus"]) <= 1500
    assert report["trace"][0]["normalized_fields"] == ["focus"]
    assert len(llm.calls) == 1


def test_one_schema_repair_is_traced_and_bounded_for_the_whole_run():
    bad = {"focus": "План", "keywords": ["one", "two", "three", "four"]}
    llm = FakeLLM([bad, PLAN])
    report = Orchestrator(llm, FakeTools(sources=[]), max_schema_repairs=1).run("U_1")
    assert len(llm.calls) == 2
    assert report["trace"][0]["validation_errors"]
    assert llm.calls[1][1]["validation_errors"]
    assert sum(x["usage"]["total_tokens"] for x in report["trace"]) == 20
    llm = FakeLLM([bad, bad])
    with pytest.raises(AgentError, match="keywords"):
        Orchestrator(llm, FakeTools(), max_schema_repairs=1).run("U_1")
    assert len(llm.calls) == 2


def test_dynamic_reference_schema_repairs_invented_company_field_once():
    wrong = deepcopy(ANALYSIS)
    wrong["findings"][0]["company_fields"] = ["invented_field"]
    llm = FakeLLM([PLAN, RESEARCH, wrong, ANALYSIS, ADVICE, APPROVED])
    report = Orchestrator(llm, FakeTools(), max_schema_repairs=1).run("U_1")
    assert report["findings"]
    assert len(llm.calls) == 6
    assert report["trace"][2]["validation_errors"] == ["findings.0.company_fields.0:enum"]
    assert "company" not in llm.calls[1][1]


def test_empty_research_stops_before_analyst_and_spends_no_more_tokens():
    llm = FakeLLM([PLAN, {"facts": []}])
    report = Orchestrator(llm, FakeTools()).run("U_1")
    assert len(llm.calls) == 2
    assert report["status"] == "partial"
    assert report["facts"] == report["findings"] == report["recommendations"] == []


def test_empty_findings_skip_advisor_and_reviewer():
    llm = FakeLLM([PLAN, RESEARCH, {"findings": []}])
    report = Orchestrator(llm, FakeTools()).run("U_1")
    assert len(llm.calls) == 3
    assert report["recommendations"] == []


def test_operator_mode_returns_explicit_partial_on_invalid_planner():
    llm = FakeLLM([{"focus": "План", "keywords": ["one", "two", "three", "four"]}])
    report = Orchestrator(llm, FakeTools(), partial_on_model_error=True).run("U_1")
    assert report["status"] == "partial"
    assert report["company"] == COMPANY
    assert report["facts"] == report["findings"] == report["recommendations"] == []
    assert any("planner" in text and "keywords" in text for text in report["limitations"])


def test_operator_mode_discards_unreviewed_outputs_when_budget_runs_out():
    llm = FakeLLM([PLAN, RESEARCH, ANALYSIS])
    graph = Orchestrator(llm, FakeTools(), partial_on_model_error=True)
    original = graph._step

    def step(role, schema, payload, trace):
        if role == "advisor":
            graph.max_total_tokens = 1
        return original(role, schema, payload, trace)

    graph._step = step
    report = graph.run("U_1")
    assert report["status"] == "partial"
    assert len(llm.calls) == 3
    assert not report["facts"] and not report["findings"] and not report["recommendations"]
    assert any("бюджет" in text for text in report["limitations"])


def test_total_budget_can_be_disabled_explicitly():
    llm = FakeLLM([PLAN])
    report = Orchestrator(llm, FakeTools(sources=[]), max_total_tokens=None).run("U_1")
    assert report["plan"] == PLAN
    assert report["trace"][0]["usage"]["total_tokens"] == 10

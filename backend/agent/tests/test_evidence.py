from copy import deepcopy
from datetime import date

import pytest

from agent.evidence import validate_recommendation_evidence
from agent.llm import AgentError
from agent.tests.test_orchestrator import ADVICE, ANALYSIS, RESEARCH, SOURCE


def test_snapshot_provenance_follows_finding():
    catalog = {"has_credit": {"value": True, "snapshot_id": "snapshot1", "source_row": 12}}
    findings = deepcopy(ANALYSIS["findings"])
    result = validate_recommendation_evidence(
        company={"company_evidence": catalog},
        facts=RESEARCH["facts"],
        findings=findings,
        recommendations=ADVICE["recommendations"],
        sources=[SOURCE],
        as_of=date(2026, 10, 23),
    )
    assert result["references_valid"]
    assert findings[0]["company_evidence"] == catalog
    assert findings[0]["interpretation_origin"] == "model"


def test_unavailable_company_value_is_rejected():
    with pytest.raises(AgentError, match="значения"):
        validate_recommendation_evidence(
            company={"company_evidence": {"has_credit": {"value": None}}},
            facts=RESEARCH["facts"],
            findings=deepcopy(ANALYSIS["findings"]),
            recommendations=ADVICE["recommendations"],
            sources=[SOURCE],
            as_of=date(2026, 10, 23),
        )


def test_future_source_is_rejected():
    with pytest.raises(AgentError, match="после даты"):
        validate_recommendation_evidence(
            company={},
            facts=RESEARCH["facts"],
            findings=[],
            recommendations=[],
            sources=[SOURCE],
            as_of=date(2026, 10, 21),
        )


def test_null_article_text_still_allows_a_title_quote():
    validate_recommendation_evidence(
        company={},
        facts=RESEARCH["facts"],
        findings=[],
        recommendations=[],
        sources=[{**SOURCE, "text": None}],
        as_of=date(2026, 10, 23),
    )


def test_quote_binding_restores_source_case_and_whitespace_only():
    from agent.evidence import bind_source_quote

    source = {"title": "Курсы валют", "text": "Официальный курс\u00a0доллара составляет\n81 рубль."}
    assert (
        bind_source_quote("официальный курс доллара составляет 81 рубль.", source)
        == (source["text"])
    )
    assert bind_source_quote("Официальный курс евро составляет 81 рубль.", source) is None
    assert bind_source_quote("Курс составляет 81 рубль.", source) is None

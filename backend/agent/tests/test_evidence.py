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

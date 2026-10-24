import json
from copy import deepcopy

import pytest
from django.core.management import call_command

from agent.grounding import observation_catalog, resolve_finding, validate_grounded_finding
from agent.orchestrator import Orchestrator
from agent.reporting import publish
from agent.tests.test_orchestrator import FakeLLM, FakeTools


@pytest.fixture
def company():
    values = {
        "out_total": "1000000000",
        "out_top1_share": "0.89",
        "out_intragroup_amount": "900000000",
        "out_concentration_usable": True,
        "in_total": "2000000000",
        "in_top1_share": "0.33",
        "in_top3_share": "0.52",
        "in_profile_coverage": "0.34",
        "in_concentration_usable": True,
    }
    return {
        "id": "TEST",
        "payment_stats": values,
        "company_evidence": {
            "payment_stats." + key: {"value": value} for key, value in values.items()
        },
    }


@pytest.fixture
def finding():
    return {
        "id": "I1",
        "kind": "neutral",
        "observations": ["C:payment_stats.out_top1_share", "M:out_intragroup_share"],
        "inference": "Крупнейший получатель определяет приоритет проверки назначения платежей.",
        "alternative": "Переводы могут отражать как финансирование, так и расчёты за товар.",
        "decision": "Начать проверку с крупнейшего получателя, сохранив остальной периметр.",
        "verification": "Финансовой службе сопоставить назначения переводов с договорами.",
        "fact_ids": [],
        "company_fields": [],
    }


def test_backend_binds_different_shares_to_their_own_labels(company, finding):
    catalog = observation_catalog(company)
    result = resolve_finding(finding, catalog)
    assert "89" in result["grounding"]["observations"][0]["text"]
    assert "90" in result["grounding"]["observations"][1]["text"]
    assert "крупнейшего получателя" in result["grounding"]["observations"][0]["text"]
    assert "внутри известной группы" in result["grounding"]["observations"][1]["text"]
    assert "payment_stats.out_intragroup_amount" in result["company_fields"]


@pytest.mark.parametrize("field", ["inference", "alternative", "decision", "verification"])
def test_model_cannot_relabel_a_real_number_in_its_prose(company, finding, field):
    finding[field] = "На крупнейшего получателя приходится 90% исходящих платежей."
    assert validate_grounded_finding(finding, company, observation_catalog(company))


def test_missing_observation_is_not_repaired_by_another_existing_value(company, finding):
    finding["observations"] = ["M:invented"]
    assert validate_grounded_finding(finding, company, observation_catalog(company))


def test_valid_grounding_is_deterministic_and_does_not_mutate_draft(company, finding):
    before = deepcopy(finding)
    catalog = observation_catalog(company)
    assert validate_grounded_finding(finding, company, catalog) == []
    assert resolve_finding(finding, catalog) == resolve_finding(finding, catalog)
    assert finding == before


def test_low_profile_coverage_does_not_erase_measured_concentration(company):
    catalog = observation_catalog(company)
    assert catalog["C:payment_stats.in_top1_share"]["value"] == "0.33"
    assert "M:in_top3_unprofiled_amount_lower_bound" in catalog
    assert "M:in_top1_exceeds_profiled_share" not in catalog


def review(supported=True):
    checks = {
        key: {
            "supported": supported,
            "reason": "Вывод ограничен выборкой и сохраняет неизвестные назначения переводов.",
        }
        for key in ("evidence", "inference", "decision", "scope", "distinct")
    }
    return {"approved_fact_ids": [], "assessments": [{"id": "I1", **checks}], "issues": []}


def run(company, outputs, **kwargs):
    class Tools(FakeTools):
        def company(self, company_id):
            return deepcopy(company)

    llm = FakeLLM(outputs)
    result = Orchestrator(llm, Tools(sources=[]), grounded=True, **kwargs).run("TEST")
    return result, llm


def test_grounded_pipeline_requires_only_reasoner_and_reasoned_review(company, finding):
    report, llm = run(company, [{"findings": [finding]}, review()])
    assert len(llm.calls) == 2
    assert [entry["role"] for entry in report["trace"]] == ["reasoner", "reasoned_reviewer"]
    assert report["schema_version"] == "4.0"
    assert report["findings"][0]["grounding"]["policy"] == "backend_numbers_only"
    assert report["recommendations"][0]["action"] == finding["verification"]
    assert report["fact_check"]["all_supported"]


def test_a_failed_scope_check_cannot_be_overridden_by_other_approvals(company, finding):
    rejected = review()
    rejected["assessments"][0]["scope"] = {
        "supported": False,
        "reason": "Проверка одного контрагента не подтверждает полноту всей выборки.",
    }
    report, _ = run(company, [{"findings": [finding]}, rejected, {"findings": [finding]}, rejected])
    assert report["findings"] == report["recommendations"] == []
    assert any("scope" in issue for issue in report["limitations"])


def test_invalid_number_never_reaches_review_or_publication(company, finding):
    finding["inference"] = "На крупнейшего получателя приходится 90% исходящего объёма."
    report, llm = run(company, [{"findings": [finding]}, {"findings": [finding]}])
    assert len(llm.calls) == 2
    assert not report["findings"]
    assert any("observations" in issue for issue in report["limitations"])


def test_publication_recomputes_grounding_and_rejects_a_changed_label(company, finding):
    report, _ = run(company, [{"findings": [finding]}, review()])
    report["findings"][0]["grounding"]["observations"][0]["label"] = "Внутригрупповые платежи"
    with pytest.raises(ValueError):
        publish(report)


def test_review_cannot_omit_a_finding(company, finding):
    omitted = {"approved_fact_ids": [], "assessments": [], "issues": []}
    report, _ = run(company, [{"findings": [finding]}, omitted], partial_on_model_error=True)
    assert not report["findings"]
    assert any("каждого вывода" in issue for issue in report["limitations"])


@pytest.mark.parametrize(
    "text",
    [
        "Для проверки достаточно одного крупнейшего получателя в группе.",
        "Это закроет наибольшую неопределённость по входящим платежам компании.",
        "Компания является крупнейшим участником наблюдаемой группы.",
    ],
)
def test_observed_overgeneralizations_are_rejected_before_review(company, finding, text):
    finding["inference"] = text
    assert validate_grounded_finding(finding, company, observation_catalog(company))


def test_negated_overgeneralization_is_not_mistaken_for_a_claim(company, finding):
    finding["inference"] = (
        "Из данных не следует, что для проверки достаточно одного крупнейшего получателя."
    )
    assert validate_grounded_finding(finding, company, observation_catalog(company)) == []


def test_republication_of_grounded_analysis_keeps_contract_and_needs_no_llm(
    company, finding, monkeypatch, tmp_path
):
    report, _ = run(company, [{"findings": [finding]}, review()])
    source = tmp_path / "grounded.json"
    source.write_text(json.dumps(report))
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    call_command("publish_analysis", str(source), offline=True, output_dir=tmp_path / "out")
    saved = json.loads(next((tmp_path / "out").rglob("analysis.json")).read_text())
    assert saved["schema_version"] == "4.0"
    assert saved["publication"]["new_model_calls"] == 0
    assert saved["fact_check"]["all_supported"]


def test_news_finding_can_use_company_evidence_without_payment_metrics(company, finding):
    finding.update(observations=[], fact_ids=["F1"], company_fields=["region"], scope="event")
    company["company_evidence"]["region"] = {"value": "Москва"}
    assert validate_grounded_finding(finding, company, {}, [{"id": "F1"}]) == []


def test_news_finding_requires_client_exposure(company, finding):
    finding.update(observations=[], fact_ids=["F1"], company_fields=[], scope="event")
    assert validate_grounded_finding(finding, company, {}, [{"id": "F1"}])


def test_synthesis_requires_multiple_events(company, finding):
    finding.update(scope="synthesis", fact_ids=["F1"])
    assert validate_grounded_finding(finding, company, observation_catalog(company), [{"id": "F1"}])


def test_summary_uses_synthesis_instead_of_repeating_first_action(company, finding):
    from agent.reporting import base_narrative

    synthesis = {**finding, "id": "I2", "scope": "synthesis", "fact_ids": ["F1", "F2"]}
    report = {
        "pipeline": "grounded",
        "company": company,
        "findings": [
            resolve_finding(finding, observation_catalog(company)),
            resolve_finding(synthesis, observation_catalog(company)),
        ],
    }
    summary = base_narrative(report)["summary"]
    assert summary["references"] == ["I2"]
    assert synthesis["inference"] in summary["text"]


def test_contract_accepts_event_coverage_and_synthesis(finding):
    from agent.schemas.outputs import GroundedAnalysis

    drafts = [
        {
            **finding,
            "id": f"I{index}",
            "scope": "event",
            "observations": [],
            "company_fields": ["region"],
            "fact_ids": [f"F{index}"],
        }
        for index in range(1, 4)
    ]
    drafts.append({**finding, "id": "I4", "scope": "synthesis", "fact_ids": ["F1", "F2"]})
    form = GroundedAnalysis(data={"findings": drafts})
    assert form.is_valid(), form.errors


def test_editor_failure_preserves_approved_news_mechanism_and_action(company, finding):
    from agent.reporting import base_narrative

    event = {**finding, "scope": "event", "fact_ids": ["F1"]}
    report = {
        "pipeline": "grounded",
        "company": company,
        "findings": [resolve_finding(event, observation_catalog(company))],
        "recommendations": [{"id": "R1", "action": event["verification"], "finding_ids": ["I1"]}],
        "facts": [{"id": "F1", "statement": "Изменились условия перевозок."}],
    }
    narrative = base_narrative(report)
    assert event["inference"] in narrative["news_assessment"]["text"]
    assert report["facts"][0]["statement"] in narrative["news_assessment"]["text"]
    assert event["verification"] in narrative["action_plan"]["text"]


def test_coverage_tracks_missing_news_without_demanding_repetition_of_same_story():
    from agent.grounding import uncovered_news_facts

    facts = [
        {"id": "F1", "evidence": [{"source_id": "s1"}]},
        {"id": "F2", "evidence": [{"source_id": "s1"}]},
        {"id": "F3", "evidence": [{"source_id": "s2"}]},
    ]
    assert uncovered_news_facts(facts, [{"fact_ids": ["F1"]}]) == ["F3"]


def test_synthesis_cannot_pass_by_splitting_one_article_into_two_facts(company, finding):
    finding.update(scope="synthesis", fact_ids=["F1", "F2"])
    facts = [{"id": fid, "evidence": [{"source_id": "same_story"}]} for fid in ("F1", "F2")]
    assert validate_grounded_finding(finding, company, observation_catalog(company), facts)


def test_payment_profile_does_not_establish_existing_customer_segments():
    from agent.grounding import inference_issues
    from agent.tests.test_expert_workflow import CARD

    claim = "Компания уже работает с мелкими и средними заказчиками по данным плательщиков."
    assert any(
        "сегменты клиентов" in issue for issue in inference_issues({**CARD, "inference": claim})
    )
    conditional = (
        "Если проверка договоров подтвердит, что компания работает с такими заказчиками, "
        "можно проверить экономику регулярного обслуживания."
    )
    assert not inference_issues({**CARD, "inference": conditional})

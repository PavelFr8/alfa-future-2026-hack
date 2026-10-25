"""Publication must remain useful, reproducible and safe when model prose fails."""

import hashlib
import json
from contextlib import nullcontext
from pathlib import Path
from zipfile import ZipFile

import pytest
from django.core.management import call_command

from agent.artifacts import save_bundle
from agent.llm import AgentError
from agent.orchestrator import Orchestrator
from agent.reporting import approve_narrative, base_narrative, check_sources, publish
from agent.schemas.outputs import NARRATIVE_SECTIONS
from agent.tests.test_orchestrator import (
    ADVICE,
    ANALYSIS,
    APPROVED,
    PLAN,
    RESEARCH,
    FakeLLM,
    FakeTools,
)
from agent.tools.company_news import CompanyUnavailable


def analysis():
    return Orchestrator(FakeLLM([PLAN, RESEARCH, ANALYSIS, ADVICE, APPROVED]), FakeTools()).run(
        "U_1"
    )


def draft(report):
    return base_narrative(report)


def test_writer_and_independent_editor_are_graph_nodes():
    example = analysis()
    llm = FakeLLM(
        [
            PLAN,
            RESEARCH,
            ANALYSIS,
            ADVICE,
            APPROVED,
            draft(example),
            {"approved_sections": list(NARRATIVE_SECTIONS), "issues": []},
        ]
    )
    report = Orchestrator(llm, FakeTools(), publish_report=True).run("U_1")
    assert [x["role"] for x in report["trace"]][-2:] == ["report_writer", "report_checker"]
    assert report["final_report"]["editorial_status"] == "model_checked"
    assert report["fact_check"]["all_supported"]
    assert not report["fact_check"]["independent_verification"]
    assert "Оглавление" in report["final_report"]["markdown"]
    assert '<html lang="ru">' in report["final_report"]["html"]


def test_unapproved_or_numerically_embellished_sections_use_safe_fallback():
    report = analysis()
    text = draft(report)
    text["summary"] = {
        "text": "Выручка увеличилась на 100 процентов, что доказано безоговорочно.",
        "references": ["D:scope"],
    }
    result, checks = approve_narrative(
        report, text, {"approved_sections": list(NARRATIVE_SECTIONS)}
    )
    assert result["summary"] == base_narrative(report)["summary"]
    assert not checks[0]["approved"]
    text["summary"]["references"] = ["C:invented"]
    _, checks = approve_narrative(report, text, {"approved_sections": list(NARRATIVE_SECTIONS)})
    assert "unknown_or_missing_references" in checks[0]["issues"]


def test_quotes_and_dates_rechecked_before_publication():
    report = analysis()
    report["facts"][0]["evidence"][0]["quote"] = "Этот текст отсутствует в статье"
    assert not check_sources(report)["all_supported"]
    with pytest.raises(ValueError, match="неподтверждёнными"):
        publish(report)


def test_company_only_finding_must_reference_verified_profile_field():
    report = analysis()
    report["facts"] = []
    report["findings"] = [
        {
            "id": "I91",
            "kind": "risk",
            "explanation": "Проверить платёжное покрытие",
            "fact_ids": [],
            "company_fields": ["invented_metric"],
        }
    ]
    report["recommendations"] = []
    assert not check_sources(report)["all_supported"]


def test_unknown_company_still_gets_complete_document_without_making_up_a_profile():
    class Unknown(FakeTools):
        def company(self, company_id):
            raise CompanyUnavailable("Нет достоверного профиля")

    report = Orchestrator(FakeLLM([]), Unknown()).run("UNKNOWN")
    assert report["final_report"]["ready"]
    assert not report["facts"]
    assert "Достоверных сведений" in report["final_report"]["markdown"]
    assert not report["final_report"]["synthesis_ready"]


def test_publication_network_failure_preserves_approved_recommendations():
    class WriterUnavailable(FakeLLM):
        def complete(self, system, payload):
            if len(self.calls) >= 5:
                raise AgentError("Шлюз временно недоступен")
            return super().complete(system, payload)

    llm = WriterUnavailable([PLAN, RESEARCH, ANALYSIS, ADVICE, APPROVED])
    report = Orchestrator(llm, FakeTools(), publish_report=True, partial_on_model_error=True).run(
        "U_1"
    )
    assert report["recommendations"] == ADVICE["recommendations"]
    assert report["final_report"]["editorial_status"] == "deterministic_fallback"
    assert any("недоступен" in x for x in report["limitations"])


def test_html_is_self_contained_and_escapes_untrusted_source_content():
    report = analysis()
    report["sources"][0]["title"] = '<img src=x onerror="alert(1)">'
    report["sources"][0]["text"] = RESEARCH["facts"][0]["evidence"][0]["quote"]
    report["sources"][0]["url"] = "javascript:alert(1)"
    publish(report)
    html = report["final_report"]["html"]
    assert "<img src=x" not in html
    assert "&lt;img" in html
    assert 'href="javascript:' not in html
    assert 'href="#factcheck"' not in html


def test_bundle_contains_all_files_hashes_and_zip_and_refuses_overwrite(tmp_path):
    report = analysis()
    result = save_bundle(report, tmp_path)
    directory = Path(result["directory"])
    manifest = json.loads((directory / "manifest.json").read_text())
    assert {
        "analysis.json",
        "final_report.html",
        "final_report.md",
        "sources.json",
        "usage.json",
        "fact_check.json",
        "trace.json",
    } <= set(manifest["files"])
    for name, item in manifest["files"].items():
        assert hashlib.sha256((directory / name).read_bytes()).hexdigest() == item["sha256"]
    with ZipFile(directory / "report_bundle.zip") as archive:
        assert archive.testzip() is None
        assert "final_report.html" in archive.namelist()
    assert not list(tmp_path.glob(".report-*"))
    with pytest.raises(FileExistsError):
        save_bundle(report, tmp_path)


def test_saved_report_can_be_published_offline_without_llm(monkeypatch, tmp_path):
    report = analysis()
    source = tmp_path / "saved.json"
    source.write_text(json.dumps(report))
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    call_command("publish_analysis", str(source), offline=True, output_dir=tmp_path / "out")
    html = list((tmp_path / "out").rglob("final_report.html"))
    assert len(html) == 1
    assert "Фактчек" not in html[0].read_text()


def test_invalid_single_editorial_section_does_not_discard_valid_sections():
    example = analysis()
    prose = draft(example)
    prose["summary"]["references"] = ["x" * 101]
    llm = FakeLLM(
        [
            PLAN,
            RESEARCH,
            ANALYSIS,
            ADVICE,
            APPROVED,
            prose,
            {"approved_sections": list(NARRATIVE_SECTIONS), "issues": []},
        ]
    )
    report = Orchestrator(llm, FakeTools(), publish_report=True).run("U_1")
    assert report["final_report"]["editorial_status"] == "mixed"
    assert not report["final_report"]["editorial_checks"][0]["approved"]
    assert all(x["approved"] for x in report["final_report"]["editorial_checks"][1:])


def test_company_evidence_tampering_is_detected():
    report = analysis()
    report["company"]["company_evidence"] = {"has_credit": {"value": False}}
    assert not check_sources(report)["all_supported"]
    with pytest.raises(ValueError):
        publish(report)


def test_stable_activity_claim_is_not_inferred_from_static_payment_aggregates():
    report = analysis()
    text = draft(report)
    text["payment_assessment"]["text"] = (
        "Платёжная статистика показывает устойчивую наблюдаемую активность компании, "
        "поэтому можно уверенно оценивать дальнейшую динамику операций."
    )
    _, checks = approve_narrative(report, text, {"approved_sections": list(NARRATIVE_SECTIONS)})
    assert "unsupported_time_stability_claim" in checks[2]["issues"]


def test_company_evidence_cannot_mask_a_broken_news_reference():
    report = analysis()
    report["company"]["company_evidence"] = {"has_credit": {"value": True}}
    report["findings"][0]["fact_ids"] = ["F999"]
    assert not check_sources(report)["reference_chains_valid"]
    with pytest.raises(ValueError, match="неподтверждёнными"):
        publish(report)


def test_valid_news_cannot_mask_a_missing_company_field():
    report = analysis()
    report["company"]["company_evidence"] = {}
    assert not check_sources(report)["reference_chains_valid"]


def test_rendered_actions_do_not_repeat_editorial_retelling():
    report = analysis()
    text = draft(report)
    text["action_plan"] = {
        "text": (
            "Сначала проверить условия кредитов: это позволит уточнить чувствительность к ставке."
        ),
        "references": ["R1"],
    }
    publish(report, text, {"approved_sections": list(NARRATIVE_SECTIONS)})
    markdown = report["final_report"]["markdown"]
    assert ADVICE["recommendations"][0]["action"] not in markdown
    assert text["action_plan"]["text"] in markdown
    assert "Ниже приведены одобренные действия" not in markdown


def test_publication_does_not_append_findings_or_service_information():
    report = analysis()
    report["company"]["company_evidence"] = {"has_credit": {"value": True}}
    publish(report)
    markdown = report["final_report"]["markdown"]
    assert report["findings"][0]["explanation"] not in markdown
    assert "Основания: Ограничения данных." in markdown
    assert "Фактчек" not in markdown


def test_editorial_claim_catalog_retains_currency_and_period():
    from agent.reporting import claims_catalog

    report = analysis()
    report["company"]["company_evidence"] = {
        "revenue": {"value": 123, "unit": "RUB", "period": "2025"}
    }
    assert claims_catalog(report)["C:revenue"] == {"value": 123, "unit": "RUB", "period": "2025"}


def test_republication_uses_new_budget_but_preserves_old_usage(monkeypatch, tmp_path):
    report = analysis()
    report["trace"] = [report["trace"][0]] * 12
    source = tmp_path / "saved.json"
    source.write_text(json.dumps(report))
    llm = FakeLLM([draft(report), {"approved_sections": list(NARRATIVE_SECTIONS), "issues": []}])
    runner = Orchestrator(llm, FakeTools(), publish_report=True)
    monkeypatch.setattr(
        "apps.analysis.management.commands.publish_analysis.analysis_runner",
        lambda: nullcontext(runner),
    )
    call_command("publish_analysis", str(source), output_dir=tmp_path / "out")
    saved = json.loads(next((tmp_path / "out").rglob("analysis.json")).read_text())
    assert saved["publication"]["new_model_calls"] == 2
    assert saved["publication"]["new_tokens"] == 20
    assert len(saved["trace"]) == 14


def test_grounded_publication_uses_the_same_writer_and_editor():
    report = analysis()
    report["pipeline"] = "grounded"
    report["findings"] = []
    report["recommendations"] = []
    prose = draft(report)
    prose["summary"]["text"] = (
        "Общая картина требует учитывать профиль компании и неопределённость "
        "внешних условий вместе, прежде чем принимать управленческое решение."
    )
    publish(report, prose, {"approved_sections": list(NARRATIVE_SECTIONS)})
    assert report["final_report"]["synthesis_ready"]
    assert report["final_report"]["narrative"] == prose
    assert prose["summary"]["text"] in report["final_report"]["markdown"]


def test_writer_can_return_long_sections_with_distinct_paragraphs():
    from agent.schemas.outputs import Narrative

    report = analysis()
    prose = draft(report)
    first = "Управленческое решение зависит от полноты сведений о компании. " * 35
    second = "Условия внешних событий требуют отдельной оценки применимости. " * 35
    prose["summary"]["text"] = first + "\n\n" + second
    assert Narrative(data=prose).is_valid()
    publish(report, prose, {"approved_sections": list(NARRATIVE_SECTIONS)})
    html = report["final_report"]["html"]
    assert f"<p>{first.strip()}</p>" in html
    assert f"<p>{second.strip()}</p>" in html


def test_service_identifiers_are_rejected_even_when_editor_approves():
    report = analysis()
    prose = draft(report)
    prose["summary"]["text"] = (
        "Основания F1 и I1 одобрены агентом, поэтому итоговый отчёт готов к публикации."
    )
    _, checks = approve_narrative(report, prose, {"approved_sections": list(NARRATIVE_SECTIONS)})
    assert "service_information_in_prose" in checks[0]["issues"]


def test_document_keeps_citation_chain_visible_next_to_interpretation():
    from agent.reporting import document_sections

    report = analysis()
    prose = draft(report)
    prose["news_assessment"]["references"] = [report["findings"][0]["id"]]
    blocks = document_sections(report, prose, {})
    news = next(block for block in blocks if block["id"] == "news_assessment")
    assert news["paragraphs"][0]["references"] == prose["news_assessment"]["references"]
    assert news["items"]
    assert any(item["url"] == report["sources"][0]["url"] for item in news["items"])

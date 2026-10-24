from datetime import date

from agent.bank_materials import load_bank_materials
from agent.expert_workflow import preserve_supported_fields
from agent.grounding import inference_issues
from agent.tests.test_expert_workflow import CARD


def test_bank_selection_is_personal_and_2021_report_is_archived():
    sources = load_bank_materials(as_of=date(2026, 10, 24), company={"okved_name": "Добыча золота"})
    assert sources[0]["source_id"] == "BANK_ALFA_GOLD_AUG26_P2"
    coal = load_bank_materials(as_of=date(2026, 10, 24), company={"okved_name": "Добыча угля"})
    assert all(s["source_id"] != "BANK_ALFA_GOLD_AUG26_P2" for s in coal)
    assert len(sources) <= 4
    assert all(not s.get("archived") for s in sources)
    assert any(s.get("archived") for s in load_bank_materials(include_archived=True))


def test_unknown_publication_date_uses_receipt_date_without_inventing_publication():
    earlier = load_bank_materials(as_of=date(2026, 10, 23))
    assert not any(s["source_id"] == "BANK_ALFA_GOLD_AUG26_P2" for s in earlier)
    gold = next(
        s
        for s in load_bank_materials(as_of=date(2026, 10, 24))
        if s["source_id"] == "BANK_ALFA_GOLD_AUG26_P2"
    )
    assert gold["published_at"] is None
    assert gold["available_at"].startswith("2026-10-24")
    assert "не указана" in gold["date_label"]


def test_short_personal_conclusion_is_validated_and_frozen_with_inference():
    draft = {**CARD, "client_takeaway": "Стоимость кредита выросла на 15% для этой компании."}
    assert any("client_takeaway" in issue for issue in inference_issues(draft))
    draft["client_takeaway"] = (
        "При плавающей ставке проверьте условия кредитного договора компании."
    )
    checks = {key: {"supported": True} for key in ("evidence", "inference", "scope", "distinct")}
    patched, fields = preserve_supported_fields(
        draft, {**draft, "client_takeaway": "Заменённый вывод"}, checks
    )
    assert patched["client_takeaway"] == draft["client_takeaway"]
    assert "client_takeaway" in fields


def test_bank_quote_is_a_separate_canonical_section_and_takeaway_is_not_rewritten():
    from agent.orchestrator import Orchestrator
    from agent.tests.test_expert_workflow import Tools, review
    from agent.tests.test_orchestrator import RESEARCH, FakeLLM
    from agent.tools.company_news import ResearchContext

    source = next(
        s
        for s in load_bank_materials(as_of=date(2026, 10, 24))
        if s["source_id"] == "BANK_ALFA_GOLD_AUG26_P2"
    )
    takeaway = (
        "Проверьте чувствительность компании к стоимости финансирования по действующему договору."
    )
    card = {
        **CARD,
        "client_takeaway": takeaway,
        "bank_relation": "context",
        "bank_view": (
            "Обзор описывает общий рыночный фон; экспозиция данной компании не подтверждена."
        ),
        "bank_evidence": [{"source_id": source["source_id"], "quote": source["text"]}],
    }

    class BankTools(Tools):
        def collect(self, company, limit, keywords):
            context = super().collect(company, limit, keywords)
            return ResearchContext(company, context.sources, context.limitations, [source])

    report = Orchestrator(
        FakeLLM([RESEARCH, card, review(["I1"]), {"findings": []}]),
        BankTools(),
        grounded=True,
        expert_pipeline=True,
        publish_report=True,
    ).run("U_1")
    assert report["expert_cards"][0]["grounding"]["draft"]["client_takeaway"] == takeaway
    assert 'class="bank-analysis"' in report["final_report"]["html"]
    assert "Аналитика Альфа-Банка" in report["final_report"]["markdown"]
    assert source["text"] in report["final_report"]["markdown"]
    assert takeaway in report["final_report"]["markdown"]
    assert report["fact_check"]["all_supported"]

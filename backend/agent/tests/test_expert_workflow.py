"""The strategist cannot rewrite or silently replace approved event opinions."""

from copy import deepcopy

from agent.orchestrator import Orchestrator
from agent.tests.test_orchestrator import RESEARCH, FakeLLM, FakeTools

COMPANY = {
    "id": "U_1",
    "okved_name": "Производство",
    "has_credit": True,
    "company_evidence": {"okved_name": {"value": "Производство"}, "has_credit": {"value": True}},
}
CARD = {
    "id": "I1",
    "scope": "event",
    "kind": "neutral",
    "observations": [],
    "inference": (
        "Сохранение ставки может поддерживать стоимость привлечения средств по плавающим договорам."
    ),
    "alternative": "При фиксированной ставке действующий договор не меняется.",
    "decision": "Проверить тип процентной ставки в действующем кредитном договоре.",
    "verification": (
        "Казначейство сверяет договор: плавающая ставка требует сценария, "
        "фиксированная сохраняет условия."
    ),
    "fact_ids": ["F1"],
    "company_fields": ["has_credit"],
}


class Tools(FakeTools):
    def company(self, company_id):
        return deepcopy(COMPANY)


def review(ids):
    checks = {
        key: {
            "supported": True,
            "reason": "Условный механизм подтверждён договорным признаком компании.",
        }
        for key in ("evidence", "inference", "decision", "scope", "distinct")
    }
    return {
        "approved_fact_ids": ["F1"],
        "assessments": [{"id": key, **deepcopy(checks)} for key in ids],
        "issues": [],
    }


def strategy():
    return {
        **CARD,
        "id": "I101",
        "scope": "strategy",
        "expert_ids": ["I1"],
        "kind": "opportunity",
        "inference": (
            "Проверенная чувствительность договора задаёт возможность выбора "
            "между сохранением условий и пересмотром структуры финансирования."
        ),
    }


def test_expert_opinion_is_preserved_and_strategy_cites_it_without_editor():
    llm = FakeLLM(
        [
            RESEARCH,
            CARD,
            review(["I1"]),
            {"findings": [strategy()]},
            review(["I101"]),
        ]
    )
    report = Orchestrator(
        llm, Tools(), grounded=True, expert_pipeline=True, publish_report=True
    ).run("U_1")
    assert [row["role"] for row in report["trace"]] == [
        "researcher",
        "news_expert",
        "reasoned_reviewer",
        "strategist",
        "strategy_reviewer",
    ]
    assert report["expert_cards"][0]["grounding"]["draft"] == CARD
    assert report["strategy_cards"][0]["grounding"]["draft"]["expert_ids"] == ["I1"]
    assert CARD["inference"] in report["final_report"]["markdown"]
    assert strategy()["inference"] in report["final_report"]["markdown"]
    assert report["expert_card_hashes"]


def test_empty_strategy_never_erases_expert_opinion():
    llm = FakeLLM([RESEARCH, CARD, review(["I1"]), {"findings": []}])
    report = Orchestrator(llm, Tools(), grounded=True, expert_pipeline=True).run("U_1")
    assert len(report["expert_cards"]) == 1
    assert report["strategy_cards"] == []
    assert report["findings"] == report["expert_cards"]


def test_strategy_failure_keeps_approved_expert_opinion():
    from agent.llm import CompletionError

    class FailingLLM(FakeLLM):
        def complete(self, system, payload):
            if "expert_cards" in payload:
                raise CompletionError("Ответ не завершён")
            return super().complete(system, payload)

    llm = FailingLLM([RESEARCH, CARD, review(["I1"])])
    report = Orchestrator(
        llm, Tools(), grounded=True, expert_pipeline=True, partial_on_model_error=True
    ).run("U_1")
    assert report["findings"][0]["grounding"]["draft"] == CARD
    assert CARD["inference"] in report["final_report"]["markdown"]


def test_saved_publication_rejects_modified_expert_opinion():
    import pytest

    from agent.reporting import publish

    llm = FakeLLM([RESEARCH, CARD, review(["I1"]), {"findings": []}])
    report = Orchestrator(llm, Tools(), expert_pipeline=True).run("U_1")
    report["expert_cards"][0]["grounding"]["draft"]["inference"] += " Новый смысл."
    with pytest.raises(ValueError, match="неподтверждёнными"):
        publish(report)


def test_targeted_repair_does_not_call_expert_again_for_approved_card():
    from agent.grounding import resolve_finding
    from agent.tests.test_orchestrator import SOURCE

    approved = resolve_finding(CARD, {})
    replacement = {**CARD, "id": "I2", "fact_ids": ["F2"]}
    source2 = {**SOURCE, "source_id": "a2", "cluster_id": "c2"}
    fact2 = {
        **RESEARCH["facts"][0],
        "id": "F2",
        "evidence": [{"source_id": "a2", "quote": SOURCE["title"]}],
    }
    llm = FakeLLM([replacement])
    runner = Orchestrator(llm, Tools(), expert_pipeline=True)
    state = {
        "company": COMPANY,
        "trace": [],
        "attempt": 1,
        "review": {"approved_finding_ids": ["I1"], "assessments": []},
        "findings": [approved],
        "facts": RESEARCH["facts"] + [fact2],
        "sources": [SOURCE, source2],
    }
    result = runner._expert_analyst(state)
    assert result["findings"][0] == approved
    assert len(llm.calls) == 1
    assert llm.calls[0][1]["event_id"] == "I2"
    assert [fact["id"] for fact in llm.calls[0][1]["facts"]] == ["F2"]
    assert llm.calls[0][1]["approved_expert_cards"][0]["id"] == "I1"
    assert [fact["id"] for fact in llm.calls[0][1]["context_facts"]] == ["F1"]


def test_first_event_draft_sees_other_verified_facts_for_temporal_consistency():
    from agent.tests.test_orchestrator import SOURCE

    fact2 = {**deepcopy(RESEARCH["facts"][0]), "id": "F2"}
    fact2["evidence"] = [{"source_id": "a2", "quote": SOURCE["title"]}]
    llm = FakeLLM([CARD, {**CARD, "id": "I2", "fact_ids": ["F2"]}])
    state = {
        "company": COMPANY,
        "trace": [],
        "attempt": 0,
        "findings": [],
        "as_of": "2026-10-25T00:00:00+00:00",
        "facts": RESEARCH["facts"] + [fact2],
        "sources": [SOURCE, {**SOURCE, "source_id": "a2", "cluster_id": "c2"}],
    }
    Orchestrator(llm, Tools(), expert_pipeline=True)._expert_analyst(state)
    assert [f["id"] for f in llm.calls[0][1]["facts"]] == ["F1"]
    assert [f["id"] for f in llm.calls[0][1]["context_facts"]] == ["F2"]
    assert llm.calls[0][1]["as_of"] == state["as_of"]


def test_strategist_cannot_cite_an_unapproved_expert():
    invalid = {**strategy(), "expert_ids": ["I999"]}
    llm = FakeLLM([RESEARCH, CARD, review(["I1"]), {"findings": [invalid]}])
    report = Orchestrator(llm, Tools(), expert_pipeline=True).run("U_1")
    assert report["strategy_cards"] == []
    assert report["expert_cards"][0]["grounding"]["draft"] == CARD


def test_company_context_is_identical_for_expert_and_strategist():
    llm = FakeLLM([RESEARCH, CARD, review(["I1"]), {"findings": []}])
    report = Orchestrator(llm, Tools(), expert_pipeline=True).run("U_1")
    hashes = {
        entry["company_context_sha256"]
        for entry in report["trace"]
        if entry["role"] in {"news_expert", "strategist"}
    }
    assert len(hashes) == 1


def test_bank_stance_requires_a_real_contiguous_quote():
    from datetime import date

    from agent.bank_search.registry import load_documents
    from agent.grounding import validate_grounded_finding

    materials = [
        {
            **load_documents(as_of=date(2026, 10, 24))[0],
            "text": "Ожидается сохранение жёстких денежно-кредитных условий.",
        }
    ]
    quoted = {
        **CARD,
        "bank_relation": "context",
        "bank_view": "Макрооценка задаёт фон проверки.",
        "bank_evidence": [{"source_id": materials[0]["source_id"], "quote": materials[0]["text"]}],
    }
    assert validate_grounded_finding(quoted, COMPANY, {}, RESEARCH["facts"], materials) == []
    quoted["bank_evidence"][0]["quote"] = "Банк считает эту компанию неплатёжеспособной."
    assert validate_grounded_finding(quoted, COMPANY, {}, RESEARCH["facts"], materials)


def test_bank_excerpt_is_not_available_before_publication_date():
    from datetime import date

    from agent.bank_search.registry import load_documents

    rows = load_documents(as_of=date(2026, 9, 6))
    assert all(row["published_at"][:10] <= "2026-09-06" for row in rows)
    assert not any(row["source_id"] == "BANK_ALFA_7M26_P1" for row in rows)


def test_republication_of_canonical_cards_never_invokes_editor(tmp_path, monkeypatch):
    import json

    from django.core.management import call_command

    llm = FakeLLM([RESEARCH, CARD, review(["I1"]), {"findings": []}])
    report = Orchestrator(llm, Tools(), expert_pipeline=True).run("U_1")
    path = tmp_path / "analysis.json"
    path.write_text(json.dumps(report))

    def forbidden():
        raise AssertionError("Редактор не должен вызываться для карточек")

    monkeypatch.setattr(
        "apps.analysis.management.commands.publish_analysis.analysis_runner", forbidden
    )
    call_command("publish_analysis", str(path), output_dir=tmp_path / "published")
    saved = json.loads(next((tmp_path / "published").rglob("analysis.json")).read_text())
    assert saved["publication"]["new_model_calls"] == 0
    assert saved["expert_cards"] == report["expert_cards"]


def test_reviewer_cannot_approve_a_card_and_report_an_error_about_it():
    from agent.grounding import resolve_finding
    from agent.tests.test_orchestrator import SOURCE

    verdict = review(["I1"])
    verdict["issues"] = ["В I1 утверждение о валюте договора не подтверждено источником."]
    llm = FakeLLM([verdict])
    runner = Orchestrator(llm, Tools(), expert_pipeline=True)
    state = {
        "company": COMPANY,
        "attempt": 0,
        "findings": [resolve_finding(CARD, {})],
        "facts": RESEARCH["facts"],
        "sources": [SOURCE],
        "recommendations": [],
    }
    result = runner._grounded_review(state, [])
    assert result["approved_finding_ids"] == []
    assert not result["assessments"][0]["evidence"]["supported"]


def test_strategy_inherits_provenance_without_recopying_company_or_fact_ids():
    idea = strategy()
    idea.pop("fact_ids")
    idea.pop("company_fields")
    llm = FakeLLM([RESEARCH, CARD, review(["I1"]), {"findings": [idea]}, review(["I101"])])
    report = Orchestrator(llm, Tools(), expert_pipeline=True).run("U_1")
    inherited = report["strategy_cards"][0]
    assert inherited["fact_ids"] == CARD["fact_ids"]
    assert inherited["company_fields"] == CARD["company_fields"]


def test_repair_changes_only_fields_not_already_supported():
    from agent.expert_workflow import preserve_supported_fields

    checks = review(["I1"])["assessments"][0]
    checks["inference"]["supported"] = False
    changed = {
        **CARD,
        "inference": "Исправленная причинная связь требует проверки договора.",
        "decision": "Другое решение, которого проверяющий не запрашивал.",
        "verification": "Другая проверка, которой не было в утверждённой части.",
    }
    patched, preserved = preserve_supported_fields(CARD, changed, checks)
    assert patched["inference"] == changed["inference"]
    assert patched["decision"] == CARD["decision"]
    assert patched["verification"] == CARD["verification"]
    assert "decision" in preserved


def test_filing_for_bankruptcy_cannot_become_completed_bankruptcy():
    from agent.grounding import validate_grounded_finding

    facts = [{"id": "F1", "statement": "В суд поступило заявление о банкротстве оператора."}]
    bad = {**CARD, "inference": "Обанкротившийся оператор создаёт условный риск для компании."}
    assert validate_grounded_finding(bad, COMPANY, {}, facts)


def test_strategist_uses_separate_model_client_and_keeps_expert_text():
    expert = FakeLLM([RESEARCH, CARD])
    critic = FakeLLM([review(["I1"]), review(["I101"])])
    strategist = FakeLLM([{"findings": [strategy()]}])
    report = Orchestrator(
        expert, Tools(), expert_pipeline=True, review_llm=critic, strategy_llm=strategist
    ).run("U_1")
    assert len(expert.calls) == 2
    assert len(strategist.calls) == 1
    assert len(critic.calls) == 2
    assert report["expert_cards"][0]["grounding"]["draft"] == CARD


def test_payer_count_cannot_prove_customer_experience():
    from agent.grounding import validate_grounded_finding

    bad = {
        **CARD,
        "inference": "Широкая база плательщиков указывает на опыт работы со многими заказчиками.",
    }
    assert validate_grounded_finding(bad, COMPANY, {}, RESEARCH["facts"])


def test_targeted_strategy_repair_keeps_other_strategy_and_all_experts():
    first, second = strategy(), {**strategy(), "id": "I102"}
    llm = FakeLLM(
        [RESEARCH, CARD, review(["I1"]), {"findings": [first, second]}, review(["I101", "I102"])]
    )
    original = Orchestrator(llm, Tools(), expert_pipeline=True).run("U_1")
    state = deepcopy(original)
    checks = review(["I102"])["assessments"][0]
    checks["inference"]["supported"] = False
    state.update(
        findings=state["expert_cards"],
        recommendations=[row for row in state["recommendations"] if row["id"] == "R1"],
        trace=[],
        approved_strategy_cards=[original["strategy_cards"][0]],
        strategy_previous_draft=[second],
        strategy_pending_checks={"I102": checks},
        strategy_feedback=["I102/inference: уточнить механизм влияния на выбор."],
        requested_strategy_ids=["I102"],
    )
    fixed = {
        **second,
        "inference": (
            "Исправленный механизм раскрывает иной выбор условий финансирования для компании."
        ),
        "decision": "Не запрошенное проверяющим изменение решения руководителя.",
    }
    repair = FakeLLM([{"findings": [fixed]}, review(["I102"])])
    result = Orchestrator(repair, Tools(), expert_pipeline=True)._strategist(state)
    assert result["expert_cards"] == original["expert_cards"]
    assert result["strategy_cards"][0] == original["strategy_cards"][0]
    assert result["strategy_cards"][1]["grounding"]["draft"]["inference"] == fixed["inference"]
    assert result["strategy_cards"][1]["grounding"]["draft"]["decision"] == second["decision"]


def test_invalid_strategy_sibling_does_not_erase_valid_candidate_after_repair_budget():
    bad = {**strategy(), "id": "I102", "observations": ["invented_observation"]}
    llm = FakeLLM(
        [
            RESEARCH,
            CARD,
            review(["I1"]),
            {"findings": [strategy(), bad]},
            review(["I101"]),
        ]
    )
    report = Orchestrator(
        llm, Tools(), grounded=True, expert_pipeline=True, max_schema_repairs=0, publish_report=True
    ).run("U_1")
    assert [card["id"] for card in report["strategy_cards"]] == ["I101"]
    assert report["trace"][3]["discarded_item_indices"] == [1]
    assert report["expert_cards"][0]["grounding"]["draft"] == CARD
    assert len(llm.calls) == 5

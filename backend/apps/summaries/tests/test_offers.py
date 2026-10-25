from apps.summaries.application.offers import MAX_OFFERS, pick_offers


def card(card_id: str, kind: str, *fact_ids: str) -> dict:
    return {"id": card_id, "kind": kind, "fact_ids": list(fact_ids)}


def report(company: dict, *, strategy=(), experts=()) -> dict:
    """Отчёт агента: факт F1 — из новости о рубле, F2 — о ключевой ставке, F3 — о рынке труда."""
    return {
        "company": company,
        "sources": [
            {"source_id": "a1", "matched_by": ["macro:fx_rub", "trade:kitay"]},
            {"source_id": "a2", "matched_by": ["macro:key_rate"]},
            {"source_id": "a3", "matched_by": ["macro:labor"]},
        ],
        "facts": [
            {"id": "F1", "evidence": [{"source_id": "a1"}]},
            {"id": "F2", "evidence": [{"source_id": "a2"}]},
            {"id": "F3", "evidence": [{"source_id": "a3"}]},
        ],
        "strategy_cards": list(strategy),
        "expert_cards": list(experts),
    }


def products(offers: list[dict]) -> list[tuple[str, str]]:
    return [(offer["card_id"], offer["product_id"]) for offer in offers]


def test_product_is_offered_next_to_the_finding_it_fits():
    offers = pick_offers(report({"has_foreign_trade": True}, strategy=[card("I101", "risk", "F1")]))

    assert products(offers) == [("I101", "ved")]
    assert offers[0]["reason"] and offers[0]["url"].startswith("https://alfabank.ru/")


def test_product_needs_a_fitting_profile_and_is_not_offered_twice():
    # Без ВЭД валютный контроль не нужен, а депозит у компании уже есть.
    company = {"has_foreign_trade": False, "has_deposit": True}
    findings = [card("I101", "risk", "F1"), card("I102", "opportunity", "F2")]

    assert pick_offers(report(company, strategy=findings)) == []
    assert products(
        pick_offers(report({}, strategy=[card("I101", "risk", "F2"), card("I102", "risk", "F2")]))
    ) == [("I101", "factoring")]


def test_strategic_findings_come_first_and_offers_are_few():
    offers = pick_offers(
        report(
            {"has_foreign_trade": True},
            strategy=[card("I101", "opportunity", "F2")],
            experts=[card("I1", "risk", "F1"), card("I2", "neutral", "F3")],
        )
    )

    assert products(offers) == [("I101", "deposits"), ("I1", "ved")]
    assert len(offers) == MAX_OFFERS


def test_findings_about_the_company_alone_get_no_advertising():
    assert pick_offers(report({"has_foreign_trade": True}, strategy=[card("I101", "risk")])) == []

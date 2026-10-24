import pytest

from agent.quality import unsupported_quantities


@pytest.mark.parametrize(
    "field,value,text",
    [
        ("payment_stats.out_top1_share", "0.6", "Объём 0,6 руб."),
        ("revenue", "0.6", "Доля 60%."),
        ("payment_stats.out_payment_count", 1000, "Объём 1 тыс. руб."),
        ("group_id", 1000, "Объём 1 тыс. руб."),
    ],
)
def test_numeric_coincidence_across_units_is_not_evidence(field, value, text):
    company = {"company_evidence": {field: {"value": value}}}
    finding = {"company_fields": [field], "explanation": text}
    assert unsupported_quantities(finding, company)


def test_million_unit_error_is_rejected_even_when_llm_approves():
    company = {"company_evidence": {"revenue": {"value": 136493}}}
    finding = {"company_fields": ["revenue"], "explanation": "Выручка 136,5 млн руб."}
    assert unsupported_quantities(finding, company) == ["136,5 млн"]
    finding["explanation"] = "Выручка 136,5 тыс. руб."
    assert unsupported_quantities(finding, company) == []


def test_rounded_share_is_supported_but_wrong_percentage_is_not():
    company = {"company_evidence": {"payment_stats.out_top1_share": {"value": "0.526"}}}
    finding = {
        "company_fields": list(company["company_evidence"]),
        "explanation": "На одного получателя приходится 53% объёма.",
    }
    assert unsupported_quantities(finding, company) == []
    finding["explanation"] = "На одного получателя приходится 85% объёма."
    assert unsupported_quantities(finding, company) == ["85%"]


def test_cited_monetary_calculation_does_not_need_boolean_as_operand():
    company = {
        "company_evidence": {
            "payment_stats.out_total": {"value": "1000000"},
            "payment_stats.out_top1_share": {"value": "0.6"},
            "payment_stats.out_concentration_usable": {"value": True},
        }
    }
    finding = {
        "company_fields": ["payment_stats.out_total", "payment_stats.out_top1_share"],
        "explanation": "Крупнейший получатель — 600 тыс. руб.",
    }
    assert unsupported_quantities(finding, company) == []


def test_wrong_unit_in_parentheses_cannot_evade_guard():
    company = {"company_evidence": {"revenue": {"value": 136493}}}
    finding = {"company_fields": ["revenue"], "explanation": "Выручка 136493 (тыс. руб.)."}
    assert unsupported_quantities(finding, company)


def test_rounding_precision_and_spelled_negative_flow_are_supported():
    company = {
        "company_evidence": {
            "payment_stats.observed_net_flow": {"value": "-25885000"},
            "payment_stats.out_between_known_groups_amount": {"value": "364300000"},
        }
    }
    finding = {
        "company_fields": list(company["company_evidence"]),
        "explanation": "Разность минус 25,9 млн руб.; внешние переводы 0,36 млрд руб.",
    }
    assert unsupported_quantities(finding, company) == []


def test_news_rate_is_supported_only_by_a_cited_verified_quote():
    fact = {"id": "F1", "evidence": [{"quote": "Регулятор снизил ставку до 14,00%."}]}
    finding = {"company_fields": [], "fact_ids": ["F1"], "explanation": "Ставка 14%."}
    assert unsupported_quantities(finding, {}, [fact]) == []
    finding["fact_ids"] = []
    assert unsupported_quantities(finding, {}, [fact]) == ["14%"]


@pytest.mark.parametrize(
    "quote,claim",
    [
        ("Цена ₽90.", "Цена 90 рублей."),
        ("Объём ₽3,5 млрд.", "Объём 3,5 млрд рублей."),
        ("Объём ₽20 млн.", "Объём 20 млн рублей."),
    ],
)
def test_ruble_prefix_preserves_monetary_magnitude(quote, claim):
    fact = {"id": "F1", "evidence": [{"quote": quote}]}
    finding = {"company_fields": [], "fact_ids": ["F1"], "explanation": claim}
    assert unsupported_quantities(finding, {}, [fact]) == []


def test_ruble_prefix_with_magnitude_does_not_authorize_unscaled_amount():
    fact = {"id": "F1", "evidence": [{"quote": "Объём ₽20 млн."}]}
    finding = {"company_fields": [], "fact_ids": ["F1"], "explanation": "Объём 20 рублей."}
    assert unsupported_quantities(finding, {}, [fact])

from pathlib import Path

import pytest

from apps.companies.domain import CounterpartyRole
from apps.companies.importer import (
    parse_amount,
    parse_companies,
    parse_countries,
    parse_flag,
    read_csv,
    top_counterparties,
    without_ambiguous_ids,
)

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.mark.parametrize(
    ("value", "expected"),
    [("1.0", True), ("0.0", False), ("", None), (None, None)],
)
def test_parse_flag(value, expected):
    assert parse_flag(value) is expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("44400000000.0", 44_400_000_000),
        ("136493.0", 136_493),
        ("", None),
        (" ", None),
    ],
)
def test_parse_amount(value, expected):
    assert parse_amount(value) == expected


def test_parse_countries_splits_strips_and_drops_duplicates():
    assert parse_countries(" КИТАЙ, ТУРЦИЯ,КИТАЙ ,") == ("КИТАЙ", "ТУРЦИЯ")
    assert parse_countries("") == ()


def test_parse_companies_reads_case_format_and_skips_rows_without_id():
    records = {r.id: r for r in parse_companies(read_csv(FIXTURES / "companies_sample.csv"))}

    assert set(records) == {"U_1", "U_2", "U_3", "U_4", "U_5"}
    beverages = records["U_1"]
    assert beverages.okved_code == "46.34"
    assert beverages.has_credit is True
    assert beverages.has_salary_project is True
    assert beverages.has_foreign_trade is True
    assert beverages.trade_countries == ("ГРУЗИЯ", "АЗЕРБАЙДЖАН")
    assert beverages.revenue == 44_400_000_000
    assert beverages.region == "Москва"
    assert records["U_4"].has_factoring is True
    assert records["U_4"].key_owner_mark is True
    assert records["U_5"].revenue is None


def test_top_counterparties_keeps_largest_suppliers_and_customers():
    known = {"U_1", "U_2", "U_3", "U_4", "U_5"}

    links = top_counterparties(read_csv(FIXTURES / "payments_sample.csv"), known, top_n=3)

    suppliers_of_u1 = [
        (link.counterparty_id, link.amount)
        for link in links
        if link.company_id == "U_1" and link.role is CounterpartyRole.PAYEE
    ]
    assert suppliers_of_u1 == [("U_4", 9_000_000), ("U_999", 7_000_000), ("U_2", 5_000_000)]
    customers_of_u1 = [
        link.counterparty_id
        for link in links
        if link.company_id == "U_1" and link.role is CounterpartyRole.PAYER
    ]
    assert customers_of_u1 == ["U_5"]


def test_top_counterparties_skips_self_payments_and_broken_amounts():
    links = top_counterparties(read_csv(FIXTURES / "payments_sample.csv"), {"U_1", "U_4"}, top_n=5)

    assert all(link.company_id != link.counterparty_id for link in links)
    customers_of_u4 = [
        (link.counterparty_id, link.amount, link.payments)
        for link in links
        if link.company_id == "U_4" and link.role is CounterpartyRole.PAYER
    ]
    assert customers_of_u4 == [("U_1", 9_000_000, 20)]


def test_top_counterparties_keeps_one_link_per_counterparty():
    rows = [
        {"BENEFICIARY": "U_2", "PAYER": "U_1", "PAY_AMT": "10.0", "PAY_CNT": "1"},
        {"BENEFICIARY": "U_2", "PAYER": "U_1", "PAY_AMT": "30.0", "PAY_CNT": "2"},
    ]

    links = top_counterparties(rows, {"U_1"}, top_n=3)

    assert [(link.counterparty_id, link.amount) for link in links] == [("U_2", 40)]


def test_ids_shared_by_different_companies_are_dropped():
    # В выгрузке кейса U_428697 встречается 12 раз, и каждый раз это другая компания.
    rows = [
        {"SYNTHETIC_U": "U_1", "MAINOKVED_CODE": "46.90"},
        {"SYNTHETIC_U": "U_2", "MAINOKVED_CODE": "41.20"},
        {"SYNTHETIC_U": "U_2", "MAINOKVED_CODE": "93.19"},
    ]

    companies, ambiguous = without_ambiguous_ids(parse_companies(rows))

    assert [company.id for company in companies] == ["U_1"]
    assert ambiguous == {"U_2"}


@pytest.mark.parametrize("value", ["bad", "nan", "inf", "-1", "1.5"])
def test_invalid_amount_is_explicit(value):
    with pytest.raises(ValueError):
        parse_amount(value)


def test_placeholder_and_large_integer_are_lossless():
    assert (
        next(parse_companies([{"SYNTHETIC_U": "U_1", "REVENUE_COMPANY": "1000"}])).revenue is None
    )
    assert parse_amount("9007199254740993") == 9007199254740993
    with pytest.raises(ValueError):
        parse_flag("bad")

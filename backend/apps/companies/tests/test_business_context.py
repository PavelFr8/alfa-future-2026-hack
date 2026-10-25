import pytest

from apps.companies.models import Company
from apps.companies.services import MIN_INDUSTRY_PEERS, business_scale, industry_position

pytestmark = pytest.mark.django_db

BILLION = 1_000_000_000


def company(pk: str, revenue: int | None, *, group: str = "", okved: str = "21.20.1") -> Company:
    return Company.objects.create(
        id=pk, okved_code=okved, okved_name="Производство лекарств", revenue=revenue, group_id=group
    )


def test_company_of_a_large_group_keeps_its_own_scale():
    # Ориентир — выручка группы свыше 15 млрд ₽; сама компания при этом небольшая.
    plant = company("U_1", 2 * BILLION, group="g1")
    company("U_2", 14 * BILLION, group="g1")

    scale = business_scale(plant)

    assert (scale.group_revenue, scale.group_members, scale.group_is_large) == (
        16 * BILLION,
        2,
        True,
    )
    assert scale.revenue == 2 * BILLION
    assert scale.share_of_group == pytest.approx(0.125)


def test_group_below_the_threshold_is_not_large_and_unknown_revenue_leaves_it_open():
    small = company("U_1", 10 * BILLION, group="g1")
    company("U_2", 4 * BILLION, group="g1")
    partly_known = company("U_3", 9 * BILLION, group="g2")
    company("U_4", None, group="g2")

    assert business_scale(small).group_is_large is False
    assert business_scale(partly_known).group_is_large is None
    assert business_scale(company("U_5", 20 * BILLION)).group_members == 1


def test_position_is_taken_at_the_most_precise_okved_level_with_enough_companies():
    for n in range(MIN_INDUSTRY_PEERS - 1):
        company(f"U_{n}", (n + 1) * BILLION, okved="21.20")
    company("U_other", 50 * BILLION, okved="21.10")
    leader = company("U_leader", 30 * BILLION, okved="21.20.1")

    position = industry_position(leader)

    # В классе 21.20 компаний ровно столько, сколько нужно, — шире не идём.
    assert (position.okved_code, position.companies, position.rank) == ("21.20", 10, 1)
    assert position.share == pytest.approx(30 / (30 + 45))
    assert industry_position(company("U_none", None)) is None


def test_small_class_falls_back_to_the_okved_division():
    for n in range(MIN_INDUSTRY_PEERS):
        company(f"U_{n}", (n + 1) * BILLION, okved="21.10")
    rare = company("U_rare", 5 * BILLION, okved="21.20")

    position = industry_position(rare)

    # Выручка выше 5 млрд ₽ у пяти компаний из одиннадцати.
    assert (position.okved_code, position.companies, position.rank) == ("21", 11, 6)
    assert position.share == pytest.approx(5 / 60)

from decimal import Decimal

import pytest

from agent.metrics import payment_diagnostics


def diagnostics(**values):
    return {
        item["metric"]: item
        for item in payment_diagnostics(
            {
                "company_evidence": {
                    "payment_stats." + key: {"value": value} for key, value in values.items()
                }
            }
        )
    }


def test_calculations_preserve_amounts_and_denominators():
    result = diagnostics(
        in_total="100.50", out_total="40.20", in_payment_count=3, in_profile_coverage="0.8"
    )
    assert Decimal(result["net_flow"]["value"]) == Decimal("60.30")
    assert Decimal(result["out_to_in"]["value"]) == Decimal("0.4")
    assert Decimal(result["in_mean_payment"]["value"]) == Decimal("33.50")
    assert Decimal(result["in_unprofiled_amount"]["value"]) == Decimal("20.10")
    assert result["out_to_in"]["company_fields"] == [
        "payment_stats.in_total",
        "payment_stats.out_total",
    ]


@pytest.mark.parametrize("value", [None, "NaN", "Infinity", "-1", "bad", True])
def test_invalid_input_does_not_create_a_numeric_claim(value):
    assert diagnostics(in_total=value, out_total="20") == {}


def test_zero_volume_is_not_an_infinite_ratio_or_average():
    result = diagnostics(
        in_total="0", out_total="20", out_payment_count=0, out_profile_coverage="1.2"
    )
    assert set(result) == {"net_flow"}
    assert result["net_flow"]["value"] == "-20"


def test_largest_counterparty_cannot_fit_inside_profiled_volume():
    result = diagnostics(
        out_total="1000",
        out_top1_share="0.6",
        out_profile_coverage="0.3",
        out_concentration_usable=True,
    )
    assert result["out_largest_counterparty_amount"]["value"] == "600.0"
    assert result["out_top1_exceeds_profiled_share"]["value"] == "0.3"


def test_unusable_concentration_never_generates_exposure_diagnostics():
    result = diagnostics(
        out_total="1000",
        out_top1_share="0.6",
        out_profile_coverage="0.3",
        out_concentration_usable=False,
    )
    assert "out_largest_counterparty_amount" not in result
    assert "out_top1_exceeds_profiled_share" not in result


def test_intragroup_volume_can_prove_largest_recipient_is_inside_group():
    result = diagnostics(
        out_total="1000",
        out_top1_share="0.89",
        out_intragroup_amount="902",
        out_concentration_usable=True,
    )
    assert result["out_top1_known_intragroup"]["value"] == "1"
    assert result["out_outside_known_group_amount"]["value"] == "98"


def test_group_membership_is_not_inferred_when_bounds_overlap():
    result = diagnostics(
        out_total="1000",
        out_top1_share="0.3",
        out_intragroup_amount="200",
        out_concentration_usable=True,
    )
    assert "out_top1_known_intragroup" not in result


def test_top_three_exposure_has_a_lower_bound_even_without_individual_profiles():
    result = diagnostics(
        in_total="1000",
        in_top1_share="0.33",
        in_top3_share="0.52",
        in_profile_coverage="0.345",
        in_concentration_usable=True,
    )
    assert Decimal(result["in_top3_unprofiled_amount_lower_bound"]["value"]) == Decimal("169.5")
    assert "in_top1_exceeds_profiled_share" not in result


def test_top_one_profile_is_known_when_it_cannot_fit_in_unprofiled_volume():
    result = diagnostics(
        out_total="1000",
        out_top1_share="0.89",
        out_profile_coverage="0.96",
        out_concentration_usable=True,
    )
    assert result["out_top1_profiled"]["value"] == "1"


def test_rounded_share_near_boundary_does_not_prove_group_membership():
    result = diagnostics(
        out_total="1000000",
        out_top1_share="0.600000",
        out_intragroup_amount="400000.1",
        out_concentration_usable=True,
    )
    assert "out_top1_known_intragroup" not in result


def test_group_revenue_share_uses_same_year_known_revenue_only():
    result = payment_diagnostics(
        {
            "company_evidence": {
                "revenue": {"value": "650"},
                "group_stats.member_revenue_sum_known_2025": {"value": "1000"},
            }
        }
    )
    assert result[0]["metric"] == "revenue_share_of_known_group"
    assert result[0]["value"] == "0.65"
    assert "не консолидированная" in result[0]["scope"]

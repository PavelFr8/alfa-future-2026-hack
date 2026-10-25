"""Reproducible diagnostics, not business conclusions or forecasts."""

from decimal import Decimal, InvalidOperation


def payment_diagnostics(company):
    catalog = company.get("company_evidence", {})
    result = []

    def value(name):
        try:
            number = Decimal(str(catalog.get("payment_stats." + name, {}).get("value")))
            return number if number.is_finite() and number >= 0 else None
        except (InvalidOperation, ValueError, TypeError):
            return None

    def add(name, number, unit, fields, formula):
        result.append(
            {
                "metric": name,
                "value": str(number),
                "unit": unit,
                "company_fields": ["payment_stats." + field for field in fields],
                "formula": formula,
                "scope": "Только наблюдаемая выборка; не прибыль и не прогноз.",
            }
        )

    def share_bounds(number):
        # A rounded source share cannot prove a strict inequality at its boundary.
        half_step = Decimal(10) ** number.as_tuple().exponent / 2
        return max(Decimal(0), number - half_step), min(Decimal(1), number + half_step)

    incoming, outgoing = value("in_total"), value("out_total")
    if incoming is not None and outgoing is not None:
        add(
            "net_flow",
            incoming - outgoing,
            "currency",
            ["in_total", "out_total"],
            "in_total - out_total",
        )
        if incoming > 0:
            add(
                "out_to_in",
                outgoing / incoming,
                "ratio",
                ["in_total", "out_total"],
                "out_total / in_total",
            )
    for side in ("in", "out"):
        total = value(f"{side}_total")
        if total is None or total == 0:
            continue
        count = value(f"{side}_payment_count")
        if count is not None and count > 0 and count == count.to_integral_value():
            add(
                f"{side}_mean_payment",
                total / count,
                "currency",
                [f"{side}_total", f"{side}_payment_count"],
                "total / payment_count",
            )
        usable = catalog.get(f"payment_stats.{side}_concentration_usable", {}).get("value")
        top1 = value(f"{side}_top1_share")
        coverage = value(f"{side}_profile_coverage")
        if usable is True and top1 is not None and top1 <= 1:
            top1_low, _ = share_bounds(top1)
            add(
                f"{side}_largest_counterparty_amount",
                total * top1,
                "currency",
                [f"{side}_total", f"{side}_top1_share", f"{side}_concentration_usable"],
                "total * top1_share (approximate: source share is rounded)",
            )
            if coverage is not None and coverage <= 1:
                coverage_low, coverage_high = share_bounds(coverage)
            if coverage is not None and coverage <= 1 and top1_low > coverage_high:
                add(
                    f"{side}_top1_exceeds_profiled_share",
                    top1 - coverage,
                    "share_gap",
                    [
                        f"{side}_top1_share",
                        f"{side}_profile_coverage",
                        f"{side}_concentration_usable",
                    ],
                    "top1_share - profile_coverage; largest counterparty cannot fit "
                    "inside all profiled volume (same nonself denominator)",
                )
            if coverage is not None and coverage <= 1 and top1_low > 1 - coverage_low:
                add(
                    f"{side}_top1_profiled",
                    1,
                    "boolean",
                    [
                        f"{side}_top1_share",
                        f"{side}_profile_coverage",
                        f"{side}_concentration_usable",
                    ],
                    "lower(top1_share) > 1 - lower(profile_coverage): largest counterparty "
                    "cannot fit in unprofiled volume; does not identify its group or role",
                )
        top3 = value(f"{side}_top3_share")
        if (
            usable is True
            and top3 is not None
            and top1 is not None
            and 0 <= top1 <= top3 <= 1
            and coverage is not None
            and coverage <= 1
        ):
            top3_low, _ = share_bounds(top3)
            _, coverage_high = share_bounds(coverage)
            lower_bound = max(Decimal(0), top3_low - coverage_high) * total
            if lower_bound > 0:
                add(
                    f"{side}_top3_unprofiled_amount_lower_bound",
                    lower_bound,
                    "currency",
                    [
                        f"{side}_total",
                        f"{side}_top1_share",
                        f"{side}_top3_share",
                        f"{side}_profile_coverage",
                        f"{side}_concentration_usable",
                    ],
                    "max(0, lower(top3_share) - upper(profile_coverage)) * total; "
                    "at least this much top-three volume lacks profiles, but which "
                    "counterparty is unprofiled is not identified; bounds allow half "
                    "a unit of the last provided decimal place",
                )
        intragroup = value(f"{side}_intragroup_amount")
        if intragroup is not None and intragroup <= total:
            add(
                f"{side}_outside_known_group_amount",
                total - intragroup,
                "currency",
                [f"{side}_total", f"{side}_intragroup_amount"],
                "total - intragroup_amount; includes unknown group membership",
            )
            add(
                f"{side}_intragroup_share",
                intragroup / total,
                "ratio",
                [f"{side}_total", f"{side}_intragroup_amount"],
                "intragroup_amount / total",
            )
            if usable is True and top1 is not None and top1 <= 1:
                if share_bounds(top1)[0] > 1 - intragroup / total:
                    add(
                        f"{side}_top1_known_intragroup",
                        1,
                        "boolean",
                        [
                            f"{side}_total",
                            f"{side}_intragroup_amount",
                            f"{side}_top1_share",
                            f"{side}_concentration_usable",
                        ],
                        "lower(top1_share) > 1 - intragroup_amount / total: largest counterparty "
                        "cannot fit outside known group; lower allows half a unit of the "
                        "last provided decimal place; group membership is per counterparty",
                    )
        if coverage is not None and coverage <= 1:
            add(
                f"{side}_unprofiled_amount",
                total * (1 - coverage),
                "currency",
                [f"{side}_total", f"{side}_profile_coverage"],
                "total * (1 - coverage)",
            )
    try:
        revenue = Decimal(str(catalog.get("revenue", {}).get("value")))
        group_revenue = Decimal(
            str(catalog.get("group_stats.member_revenue_sum_known_2025", {}).get("value"))
        )
        if (
            revenue.is_finite()
            and group_revenue.is_finite()
            and 0 <= revenue <= group_revenue
            and group_revenue > 0
        ):
            result.append(
                {
                    "metric": "revenue_share_of_known_group",
                    "value": str(revenue / group_revenue),
                    "unit": "ratio",
                    "formula": "revenue / member_revenue_sum_known_2025",
                    "company_fields": ["revenue", "group_stats.member_revenue_sum_known_2025"],
                    "scope": (
                        "Доля в сумме известной выручки участников, не консолидированная выручка."
                    ),
                }
            )
    except (InvalidOperation, ValueError, TypeError):
        pass
    return result

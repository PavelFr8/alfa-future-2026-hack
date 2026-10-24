"""Fail closed on unsupported monetary magnitudes and percentages in findings.

This is a numeric guard, not a proof of the surrounding causal interpretation.
Only explicitly unit-bearing literals are checked; dates and proposed task counts
are not treated as financial claims. Rounding is allowed to the precision of the written quantity.
"""

import re
from decimal import Decimal, InvalidOperation

from agent.metrics import payment_diagnostics

QUANTITY = re.compile(
    r"(?<![\w.,])([-−+]?\d+(?:[ \u00a0]\d{3})*(?:[.,]\d+)?)\s*(?:\(\s*)?"
    r"(млрд|млн|тыс\.?|%|процент(?:ов|а)?|руб(?:лей|ля|ль|\.)?)",
    re.I,
)


def quantity_text(text):
    """Normalize the ruble prefix used by publishers before matching typed literals."""
    return re.sub(
        r"₽\s*([-−+]?\d+(?:[ \u00a0]\d{3})*(?:[.,]\d+)?)(?:\s*(млрд|млн|тыс\.?))?",
        lambda match: " ".join(part for part in (match[1], match[2], "руб.") if part),
        text,
        flags=re.I,
    )


def quantity_kind(key, evidence):
    """Do not let an identifier/count validate money, or money validate a share."""
    unit = evidence.get("unit", "")
    if (
        unit in {"RUB", "currency"}
        or key == "revenue"
        or key.endswith(("_total", "_amount", "observed_net_flow", "member_revenue_sum_known_2025"))
    ):
        return "money"
    if unit in {"ratio", "share_gap"} or key.endswith(
        ("_share", "_coverage", "_hhi", "revenue_coverage_known_members")
    ):
        return "share"
    return None


def unsupported_quantities(finding, company, facts=()):
    catalog = company.get("company_evidence", {})
    fields = set(finding["company_fields"])
    values = {"money": [], "share": []}
    for key in fields:
        evidence = catalog.get(key, {})
        value = evidence.get("value")
        kind = quantity_kind(key, evidence)
        try:
            number = Decimal(str(value))
            if number.is_finite() and kind:
                values[kind].append(number)
        except (InvalidOperation, ValueError):
            pass
    for item in payment_diagnostics(company):
        operands = {
            key for key in item["company_fields"] if not key.endswith("concentration_usable")
        }
        if operands <= fields:
            kind = quantity_kind("", item)
            if kind:
                values[kind].append(Decimal(item["value"]))
    cited_fact_ids = set(finding.get("fact_ids", []))
    for fact in facts:
        if fact["id"] not in cited_fact_ids:
            continue
        for evidence in fact.get("evidence", []):
            for match in QUANTITY.finditer(quantity_text(evidence["quote"])):
                literal, unit = match.groups()
                number = Decimal(
                    literal.replace(" ", "")
                    .replace("\u00a0", "")
                    .replace(",", ".")
                    .replace("−", "-")
                )
                unit = unit.lower()
                if unit == "%" or unit.startswith("процент"):
                    number /= 100
                elif unit == "млрд":
                    number *= 10**9
                elif unit == "млн":
                    number *= 10**6
                elif unit.startswith("тыс"):
                    number *= 1000
                kind = "share" if unit == "%" or unit.startswith("процент") else "money"
                values[kind].append(number)
    errors = []
    for match in QUANTITY.finditer(quantity_text(finding["explanation"])):
        literal, unit = match.groups()
        number = Decimal(
            literal.replace(" ", "").replace("\u00a0", "").replace(",", ".").replace("−", "-")
        )
        unit = unit.lower()
        if unit.startswith("процент"):
            unit = "%"
        multiplier = (
            Decimal(10) ** 9
            if unit == "млрд"
            else Decimal(10) ** 6
            if unit == "млн"
            else Decimal(1000)
            if unit.startswith("тыс")
            else 1
        )
        claimed = number * multiplier
        # Financial prose commonly spells the sign ("минус", "отток").
        # This guard checks magnitudes; polarity remains a semantic review check.
        if unit != "%":
            claimed = abs(claimed)
        quantum = Decimal(10) ** number.as_tuple().exponent * multiplier
        candidates = (
            [value * 100 for value in values["share"]]
            if unit == "%"
            else [abs(value) for value in values["money"]]
        )
        if not any(
            abs(claimed - expected)
            <= max(quantum / 2, Decimal("0.005") if unit == "%" else Decimal(1))
            for expected in candidates
        ):
            errors.append(match.group())
    return errors

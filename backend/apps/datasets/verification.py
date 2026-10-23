"""Independent, read-only reconciliation of stored features against raw DB rows.

Payments are grouped by pair in SQL. Python retains only per-company totals,
three largest counterparties and sector buckets, never all payment rows. Decimal
arithmetic avoids float loss; published CSV ratios allow 1e-12 rounding error.
"""

import heapq
from collections import Counter, defaultdict
from decimal import Decimal

from django.db.models import Sum

from apps.companies.importer import parse_companies
from apps.companies.models import Company
from apps.payments.models import CompanyStats, GroupStats, PaymentObservation, SectorExposure

from .models import PersonLink, RawCompany, RegistryEntry


def _equal(actual, expected):
    if expected is None:
        return actual is None
    if isinstance(expected, bool):
        return actual == str(expected)
    if isinstance(expected, str):
        return actual == expected
    if isinstance(expected, int):
        return actual is not None and Decimal(actual) == expected
    return actual is not None and abs(Decimal(actual) - expected) <= Decimal("1e-12")


def recompute(snapshot):
    """Return independently computed company/group/sector facts for one snapshot."""
    technical = set(
        RegistryEntry.objects.filter(snapshot=snapshot, status="technical").values_list(
            "external_id", flat=True
        )
    )
    companies, groups = {}, defaultdict(Counter)
    for row in RawCompany.objects.filter(source__snapshot=snapshot).iterator(chunk_size=2000):
        if row.external_id in technical:
            groups[row.values["GROUP_ID"]]["contains_technical_profile"] = True
            continue
        record = next(parse_companies([row.values]))
        companies[record.id] = record
        group = groups[record.group_id]
        group["member_count_observed"] += 1
        if record.revenue is not None:
            group["revenue_known_members"] += 1
            group["member_revenue_sum_known_2025"] += record.revenue
    counts, top, sectors = defaultdict(Counter), defaultdict(list), Counter()
    pairs = (
        PaymentObservation.objects.filter(snapshot=snapshot)
        .values("payer_id", "beneficiary_id")
        .annotate(amount_sum=Sum("amount"), count_sum=Sum("count"))
        .order_by()
        .iterator(chunk_size=2000)
    )
    for row in pairs:
        payer, payee = row["payer_id"], row["beneficiary_id"]
        amount, count = int(row["amount_sum"]), row["count_sum"]
        if payer == payee:
            if payer in companies:
                counts[payer]["self_payment_amount"] += amount
                groups[companies[payer].group_id]["self_payment_amount"] += amount
            continue
        pg = companies[payer].group_id if payer in companies else None
        bg = companies[payee].group_id if payee in companies else None
        kind = (
            ("intragroup" if pg == bg else "between_known_groups")
            if pg and bg
            else "unclassified_group"
        )
        for owner, cp, direction in ((payer, payee, "out"), (payee, payer, "in")):
            if owner not in companies:
                continue
            values = counts[owner]
            values[direction + "_total"] += amount
            values[direction + "_payment_count"] += count
            values[direction + "_counterparties"] += 1
            values[direction + "_squares"] += amount * amount
            values[direction + "_known"] += amount if cp in companies else 0
            values[direction + "_technical"] += amount if cp in technical else 0
            values[direction + "_" + kind + "_amount"] += amount
            heap = top[owner, direction]
            heapq.heappush(heap, amount)
            if len(heap) > 3:
                heapq.heappop(heap)
            sector = companies[cp].okved_code[:2] if cp in companies else "__UNPROFILED__"
            sectors[owner, direction, sector] += amount
            if direction == "in" and kind == "intragroup":
                groups[companies[owner].group_id]["internal_amount_once"] += amount
    people = defaultdict(set)
    for person, company in (
        PersonLink.objects.filter(source__snapshot=snapshot)
        .values_list("person_id", "company_id")
        .distinct()
        .iterator()
    ):
        people[person].add(company)
    for members in people.values():
        for company in members:
            counts[company]["linked_people_count"] += 1
            counts[company]["shared_people_count"] += int(len(members) > 1)
    for cid in companies:
        values = counts[cid]
        for direction in ("in", "out"):
            total = values[direction + "_total"]
            usable = total > 0 and not values[direction + "_technical"]
            values[direction + "_concentration_usable"] = bool(usable)
            for field, numerator in (
                ("profile_coverage", values[direction + "_known"]),
                ("ambiguous_counterparty_share", values[direction + "_technical"]),
            ):
                values[direction + "_" + field] = Decimal(numerator) / total if total else None
            for field, numerator, denominator in (
                ("top1_share", max(top[cid, direction], default=0), total),
                ("top3_share", sum(top[cid, direction]), total),
                ("hhi", values[direction + "_squares"], total * total),
            ):
                values[direction + "_" + field] = (
                    Decimal(numerator) / denominator if usable else None
                )
        values["observed_activity"] = bool(values["in_total"] or values["out_total"])
        values["observed_net_flow"] = values["in_total"] - values["out_total"]
    for values in groups.values():
        members, known = values["member_count_observed"], values["revenue_known_members"]
        values["revenue_missing_members"] = members - known
        values["revenue_coverage_known_members"] = Decimal(known) / members if members else None
        values["contains_technical_profile"] = bool(values["contains_technical_profile"])
        revenue = values["member_revenue_sum_known_2025"] if known else None
        values["member_revenue_sum_known_2025"] = revenue
        values["large_group_status"] = (
            "confirmed_large"
            if revenue is not None and revenue > 15000000000
            else "below_threshold_on_provided_members"
            if members and known == members and not values["contains_technical_profile"]
            else "unknown_missing_data"
        )
    return companies, counts, groups, sectors


def verify_snapshot(snapshot):
    """Raise on missing/miscomputed API features; never change the active dataset."""
    from .context import GROUP_FIELDS, PAYMENT_FIELDS

    companies, counts, groups, sectors = recompute(snapshot)
    checked = Counter()

    def check(condition, message):
        if not condition:
            raise ValueError(message)

    for stats in CompanyStats.objects.filter(snapshot=snapshot).iterator():
        check(stats.company_id in companies, f"Лишняя компания: {stats.company_id}")
        for field in PAYMENT_FIELDS:
            check(
                field in stats.values
                and _equal(stats.values[field], counts[stats.company_id][field]),
                f"Не совпал {stats.company_id}: {field}",
            )
        check(stats.group_status == groups[stats.group_id]["large_group_status"], "Статус компании")
        checked["companies"] += 1
    check(checked["companies"] == len(companies), "Неполный набор компаний")
    for stats in GroupStats.objects.filter(snapshot=snapshot).iterator():
        check(stats.group_id in groups, "Лишняя группа")
        for field in GROUP_FIELDS:
            check(
                field in stats.values
                and _equal(stats.values[field], groups[stats.group_id][field]),
                f"Не совпала группа {stats.group_id}: {field}",
            )
        checked["groups"] += 1
    check(checked["groups"] == len(groups), "Неполный набор групп")
    for row in SectorExposure.objects.filter(snapshot=snapshot).iterator():
        key = row.company_id, row.direction, row.okved2
        check(key in sectors and row.amount == sectors.pop(key), f"Отраслевая сумма: {key}")
        total = counts[row.company_id][row.direction + "_total"]
        check(abs(row.share - row.amount / total) <= Decimal("1e-12"), f"Отраслевая доля: {key}")
        checked["sector_buckets"] += 1
    check(not sectors, "Отсутствуют отраслевые зависимости")
    for current in Company.objects.iterator():
        record = companies.get(current.pk)
        check(record is not None, "Лишний текущий профиль")
        for field in (
            "revenue",
            "revenue_raw",
            "has_credit",
            "has_leasing",
            "has_factoring",
            "has_deposit",
            "has_foreign_trade",
            "has_salary_project",
            "group_id",
        ):
            check(
                getattr(current, field) == getattr(record, field), f"Профиль {current.pk}: {field}"
            )
        checked["current_profiles"] += 1
    check(checked["current_profiles"] == len(companies), "Неполные текущие профили")
    return dict(checked)

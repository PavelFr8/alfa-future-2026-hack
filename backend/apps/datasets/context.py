"""Числа вычислены backend; каждое значение имеет ссылку на версию и исходник."""

from dataclasses import asdict
from decimal import Decimal

from apps.companies.models import Company
from apps.companies.services import get_profile, industry_position
from apps.payments.models import CompanyStats, GroupStats, SectorExposure

from .models import DatasetState, RawCompany, RegistryEntry

PAYMENT_FIELDS = (
    "in_total",
    "out_total",
    "in_payment_count",
    "out_payment_count",
    "in_counterparties",
    "out_counterparties",
    "in_profile_coverage",
    "out_profile_coverage",
    "in_top1_share",
    "out_top1_share",
    "in_top3_share",
    "out_top3_share",
    "in_hhi",
    "out_hhi",
    "in_concentration_usable",
    "out_concentration_usable",
    "self_payment_amount",
    "in_intragroup_amount",
    "out_intragroup_amount",
    "in_between_known_groups_amount",
    "out_between_known_groups_amount",
    "in_unclassified_group_amount",
    "out_unclassified_group_amount",
    "in_ambiguous_counterparty_share",
    "out_ambiguous_counterparty_share",
    "observed_activity",
    "observed_net_flow",
    "linked_people_count",
    "shared_people_count",
)
GROUP_FIELDS = (
    "member_count_observed",
    "member_revenue_sum_known_2025",
    "revenue_known_members",
    "revenue_missing_members",
    "revenue_coverage_known_members",
    "large_group_status",
    "internal_amount_once",
    "self_payment_amount",
    "contains_technical_profile",
)


def active_snapshot():
    state = DatasetState.objects.select_related("active").filter(pk=1).first()
    return state.active if state and state.active_id else None


def typed(value):
    if value is None:
        return None
    if value in ("True", "False"):
        return value == "True"
    return value


def get_company_context(company_id):
    snapshot = active_snapshot()
    profile = get_profile(company_id, snapshot=snapshot)
    if profile is None:
        status = RegistryEntry.objects.filter(snapshot=snapshot, external_id=company_id).first()
        if status:
            raise ValueError(f"{company_id}: {status.status}; достоверный профиль отсутствует")
        raise ValueError(f"Компания {company_id} не найдена")
    company = asdict(profile)
    company["is_large_company"] = profile.is_large if profile.revenue is not None else None
    company["is_large_group"] = {
        "confirmed_large": True,
        "below_threshold_on_provided_members": False,
    }.get(profile.group_status)
    company["counterparty_limit_per_direction"] = 3
    unavailable = {}
    evidence = {}
    limitations = ["Платёж подтверждает наблюдаемую связь, но не поставку, продажу или владение."]
    source = None
    if snapshot:
        source = RawCompany.objects.filter(
            source__snapshot=snapshot, external_id=company_id
        ).first()
    provenance = {
        "snapshot_id": snapshot.pk if snapshot else None,
        "feature_version": snapshot.feature_version if snapshot else None,
        "profile_as_of": str(snapshot.profile_as_of)
        if snapshot and snapshot.profile_as_of
        else None,
    }
    for field, value in company.items():
        if field in {
            "id",
            "snapshot_id",
            "sector_exposure",
            "data_quality",
            "counterparties",
            "group_status",
            "is_large_company",
            "is_large_group",
            "counterparty_limit_per_direction",
        }:
            continue
        if value is not None and value not in ("", [], ()):
            evidence[field] = {
                "value": value,
                **provenance,
                "source": "raw_company" if source else "legacy_company",
                "source_file_id": source.source_id if source else None,
                "source_row": source.row_no if source else None,
                "period": "2025" if field == "revenue" else None,
                "unit": "RUB" if field == "revenue" else None,
                "limitation": (
                    "FTS_FLAG требует уточнения и не доказывает отсутствие ВЭД."
                    if field == "has_foreign_trade"
                    else "Дата актуальности профиля неизвестна."
                ),
            }
    company["provenance"] = provenance
    if not snapshot:
        limitations.append("Аудированный срез не загружен; платёжная статистика недоступна.")
    else:
        stats = CompanyStats.objects.get(snapshot=snapshot, company_id=company_id)
        group = GroupStats.objects.get(snapshot=snapshot, group_id=stats.group_id)
        company["payment_stats"] = {k: typed(stats.values.get(k)) for k in PAYMENT_FIELDS}
        company["group_stats"] = {k: typed(group.values.get(k)) for k in GROUP_FIELDS}
        company["sector_exposure"] = get_payment_exposure(company_id, snapshot)
        company["period"] = {
            "currency": snapshot.currency,
            "revenue_year": snapshot.revenue_year,
            "payment_period_start": str(snapshot.payment_period_start),
            "payment_period_end": str(snapshot.payment_period_end)
            if snapshot.payment_period_end
            else None,
        }
        file_ids = dict(snapshot.files.values_list("name", "pk"))
        for prefix, values, table in (
            ("payment_stats", company["payment_stats"], "company_features.csv"),
            ("group_stats", company["group_stats"], "group_features.csv"),
        ):
            for field, value in values.items():
                if value is None:
                    continue
                evidence[f"{prefix}.{field}"] = {
                    "value": value,
                    **provenance,
                    "source": table,
                    "source_file_id": file_ids[table],
                    "entity_id": company_id if prefix == "payment_stats" else stats.group_id,
                    "period": company["period"],
                    "unit": "RUB"
                    if "amount" in field
                    or field.endswith("_total")
                    or field in ("observed_net_flow", "member_revenue_sum_known_2025")
                    else None,
                    "limitation": (
                        "Только предоставленная выборка; конец платёжного периода неизвестен."
                    ),
                }
        for field, value in company["payment_stats"].items():
            if value is not None:
                continue
            direction = field.split("_", 1)[0]
            total = stats.values.get(f"{direction}_total")
            reason = "source_not_provided"
            if total is not None and Decimal(total) == 0:
                reason = "no_observed_payment_volume"
            elif field.endswith(("_hhi", "_top1_share", "_top3_share")):
                if typed(stats.values.get(f"{direction}_concentration_usable")) is False:
                    reason = "concentration_unusable"
            unavailable[f"payment_stats.{field}"] = reason
        company["payment_activity_status"] = (
            "observed"
            if typed(stats.values.get("observed_activity")) is True
            else "no_observed_payments"
            if typed(stats.values.get("observed_activity")) is False
            else "unknown"
        )
        for direction in ("in", "out"):
            coverage = stats.values.get(direction + "_profile_coverage")
            if coverage is not None and Decimal(coverage) < Decimal("1"):
                limitations.append(
                    f"{direction}: профили контрагентов покрывают {coverage} наблюдаемого объёма."
                )
            if stats.values.get(direction + "_concentration_usable") != "True":
                limitations.append(f"{direction}: концентрация не определена либо непригодна.")
        limitations.append(
            "Выручка относится к 2025 году; платежи — с января 2026, конец периода неизвестен."
        )
    for key, value in company.get("data_quality", {}).items():
        if value:
            limitations.append(f"Диагностический флаг: {key}.")
    if provenance["profile_as_of"] is None:
        unavailable["provenance.profile_as_of"] = "source_not_provided"
    if snapshot and snapshot.payment_period_end is None:
        unavailable["period.payment_period_end"] = "source_not_provided"
    for field, value in company.items():
        if value is None:
            unavailable.setdefault(field, "source_not_provided")
    if company["revenue"] is None:
        unavailable["revenue"] = "source_missing_or_placeholder"
        unavailable["is_large_company"] = "revenue_missing"
    if company["is_large_group"] is None:
        unavailable["is_large_group"] = "group_data_incomplete"
    company["unavailable_fields"] = unavailable

    # Make the already loaded top counterparties and sector exposures citable.
    # Previously these arrays were omitted from model context or had no allowed
    # company_fields, so the analyst could only ask for data we already possess.
    for collection, fields in (
        ("counterparties", ("company_id", "role", "amount", "okved_code", "okved_name")),
        ("sector_exposure", ("direction", "okved2", "amount", "share", "denominator")),
    ):
        counts = {}
        for index, row in enumerate(company.get(collection, [])):
            side = row.get("role", row.get("direction"))
            counts[side] = counts.get(side, 0) + 1
            if counts[side] > 3:
                continue
            for field in fields:
                value = row.get(field)
                if value is None or value == "":
                    continue
                evidence[f"{collection}.{index}.{field}"] = {
                    "value": value,
                    **provenance,
                    "source": "observed_counterparties"
                    if collection == "counterparties"
                    else "sector_exposure",
                    "period": company.get("period"),
                    "unit": "RUB" if field == "amount" else "ratio" if field == "share" else None,
                    "limitation": (
                        "Наблюдаемая связь; роль payer/payee не означает покупку/поставку."
                    ),
                }

    # Optional evidence metadata is omitted, while factual nulls keep their meaning.
    def compact(value):
        if isinstance(value, dict):
            return {k: compact(v) for k, v in value.items() if v is not None}
        return value

    company["company_evidence"] = compact(evidence)
    company["limitations"] = limitations
    # Положение в отрасли — среди компаний того же ОКВЭД в данных кейса, а не доля рынка.
    record = Company.objects.filter(pk=company_id).first()
    position = industry_position(record) if record else None
    company["industry_position"] = asdict(position) if position else None
    return company


def get_group_stats(company_id):
    context = get_company_context(company_id)
    return {
        "snapshot_id": context["provenance"]["snapshot_id"],
        "group_id": context["group_id"],
        "values": context.get("group_stats"),
        "limitations": context["limitations"],
    }


def get_payment_exposure(company_id, snapshot=None):
    snapshot = snapshot or active_snapshot()
    if not snapshot:
        return []
    return [
        {
            "direction": row.direction,
            "okved2": row.okved2,
            "amount": str(row.amount),
            "share": str(row.share),
            "snapshot_id": snapshot.pk,
            "unit": "RUB",
            "denominator": "all_observed_nonself_amount",
        }
        for row in SectorExposure.objects.filter(snapshot=snapshot, company_id=company_id).order_by(
            "direction", "-amount"
        )
    ]

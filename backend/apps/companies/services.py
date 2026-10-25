from dataclasses import asdict, dataclass
from pathlib import Path

from django.db import transaction
from django.db.models import Count, Sum

from .domain import (
    LARGE_BUSINESS_REVENUE,
    CompanyProfile,
    CounterpartyLink,
    CounterpartyRole,
)
from .importer import parse_companies, read_csv, top_counterparties, without_ambiguous_ids
from .models import Company, Counterparty

BATCH_SIZE = 2000
# С меньшим числом соседей «место в отрасли» ничего не говорит: берём уровень ОКВЭД шире.
MIN_INDUSTRY_PEERS = 10


@dataclass(frozen=True)
class BusinessScale:
    """Масштаб бизнеса по разъяснению организаторов: по выручке группы компаний.

    Ориентир крупного бизнеса — выручка группы свыше 15 млрд ₽. Компания группы не
    становится крупной сама по себе, поэтому рядом — её собственная выручка и доля.
    """

    group_revenue: int | None
    group_members: int
    # None — у части участников группы выручка неизвестна, и сумма может быть больше.
    group_is_large: bool | None
    revenue: int | None
    share_of_group: float | None


@dataclass(frozen=True)
class IndustryPosition:
    """Место по выручке среди компаний того же ОКВЭД в данных кейса — не доля рынка."""

    okved_code: str
    companies: int
    rank: int
    share: float


@dataclass(frozen=True)
class ImportReport:
    companies: int
    counterparties: int
    skipped_ids: frozenset[str] = frozenset()


def import_dataset(companies_csv: Path, payments_csv: Path | None, top_n: int = 3) -> ImportReport:
    """Полностью заменяет компании и их контрагентов данными из CSV кейса."""
    from apps.datasets.context import active_snapshot

    if active_snapshot():
        raise ValueError("Активен аудированный срез: используйте import_audited_dataset.")
    records, ambiguous_ids = without_ambiguous_ids(parse_companies(read_csv(companies_csv)))
    okved_by_company = {record.id: (record.okved_code, record.okved_name) for record in records}
    links = []
    if payments_csv is not None:
        links = top_counterparties(read_csv(payments_csv), set(okved_by_company), top_n)

    companies = [
        Company(**{**asdict(record), "trade_countries": list(record.trade_countries)})
        for record in records
    ]
    counterparties = []
    for link in links:
        okved_code, okved_name = okved_by_company.get(link.counterparty_id, ("", ""))
        counterparties.append(
            Counterparty(
                company_id=link.company_id,
                counterparty_id=link.counterparty_id,
                role=link.role,
                amount=link.amount,
                payments=link.payments,
                okved_code=okved_code,
                okved_name=okved_name,
            )
        )

    with transaction.atomic():
        Counterparty.objects.all().delete()
        Company.objects.all().delete()
        Company.objects.bulk_create(companies, batch_size=BATCH_SIZE)
        Counterparty.objects.bulk_create(counterparties, batch_size=BATCH_SIZE)
    return ImportReport(
        companies=len(companies),
        counterparties=len(counterparties),
        skipped_ids=frozenset(ambiguous_ids),
    )


def get_profile(company_id: str, *, snapshot=None) -> CompanyProfile | None:
    from apps.datasets.models import DatasetState, RawCompany, RegistryEntry
    from apps.payments.models import CompanyStats, SectorExposure

    if snapshot is None:
        state = DatasetState.objects.select_related("active").filter(pk=1).first()
        snapshot = state.active if state and state.active_id else None
    if snapshot:
        if not RegistryEntry.objects.filter(
            snapshot=snapshot, external_id=company_id, status="profiled"
        ).exists():
            return None
        row = RawCompany.objects.filter(source__snapshot=snapshot, external_id=company_id).first()
        if row is None:
            return None
        record = next(parse_companies([row.values]))
        company = Company(**{**asdict(record), "trade_countries": list(record.trade_countries)})
        stats = CompanyStats.objects.get(snapshot=snapshot, company_id=company_id)
        exposure = tuple(
            {"direction": x.direction, "okved2": x.okved2, "share": str(x.share)}
            for x in SectorExposure.objects.filter(snapshot=snapshot, company_id=company_id)
        )
        from apps.payments.services import snapshot_counterparties

        return to_profile(
            company,
            stats=stats,
            exposure=exposure,
            links=snapshot_counterparties(company_id, snapshot),
        )
    company = Company.objects.prefetch_related("counterparties").filter(pk=company_id).first()
    return to_profile(company) if company else None


def to_profile(company: Company, *, stats=None, exposure=(), links=None) -> CompanyProfile:
    return CompanyProfile(
        id=company.id,
        group_id=company.group_id,
        snapshot_id=stats.snapshot_id if stats else None,
        group_status=stats.group_status if stats else "unknown_missing_data",
        sector_exposure=exposure,
        data_quality={
            "revenue_missing": company.revenue is None,
            "fts_country_without_flag": bool(company.trade_countries)
            and company.has_foreign_trade is False,
            "fts_flag_without_country": company.has_foreign_trade is True
            and not company.trade_countries,
            "employee_source_conflict": bool(
                company.workers_fns
                and company.workers_spark
                and company.workers_fns != company.workers_spark
            ),
        },
        okved_code=company.okved_code,
        okved_name=company.okved_name,
        region=company.region,
        revenue=company.revenue,
        workers=company.workers_fns,
        has_credit=company.has_credit,
        has_leasing=company.has_leasing,
        has_factoring=company.has_factoring,
        has_deposit=company.has_deposit,
        has_salary_project=company.has_salary_project,
        has_foreign_trade=company.has_foreign_trade,
        trade_countries=tuple(company.trade_countries),
        counterparties=tuple(
            CounterpartyLink(
                company_id=counterparty.counterparty_id,
                role=CounterpartyRole(counterparty.role),
                amount=counterparty.amount,
                okved_code=counterparty.okved_code,
                okved_name=counterparty.okved_name,
            )
            for counterparty in (company.counterparties.all() if links is None else links)
        ),
    )


def business_scale(company: Company) -> BusinessScale:
    """Выручка группы — сумма известной выручки её участников из данных кейса."""
    members = (
        Company.objects.filter(group_id=company.group_id)
        if company.group_id
        else Company.objects.filter(pk=company.pk)
    )
    totals = members.aggregate(members=Count("id"), known=Count("revenue"), revenue=Sum("revenue"))
    group_revenue = totals["revenue"] if totals["known"] else None
    if group_revenue is not None and group_revenue > LARGE_BUSINESS_REVENUE:
        group_is_large = True
    elif totals["known"] == totals["members"]:
        group_is_large = False
    else:
        group_is_large = None
    return BusinessScale(
        group_revenue=group_revenue,
        group_members=totals["members"],
        group_is_large=group_is_large,
        revenue=company.revenue,
        share_of_group=company.revenue / group_revenue
        if company.revenue is not None and group_revenue
        else None,
    )


def industry_position(company: Company) -> IndustryPosition | None:
    """Самый точный уровень ОКВЭД (класс, группа, раздел), где компаний хватает для сравнения."""
    if company.revenue is None or not company.okved_code:
        return None
    for prefix in dict.fromkeys(
        (company.okved_code[:5], company.okved_code[:4], company.okved_code[:2])
    ):
        peers = Company.objects.filter(okved_code__startswith=prefix, revenue__isnull=False)
        totals = peers.aggregate(companies=Count("id"), revenue=Sum("revenue"))
        if totals["companies"] >= MIN_INDUSTRY_PEERS and totals["revenue"]:
            return IndustryPosition(
                okved_code=prefix.rstrip("."),
                companies=totals["companies"],
                rank=peers.filter(revenue__gt=company.revenue).count() + 1,
                share=company.revenue / totals["revenue"],
            )
    return None

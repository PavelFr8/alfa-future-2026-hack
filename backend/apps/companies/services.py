from dataclasses import asdict, dataclass
from pathlib import Path

from django.db import transaction

from .domain import CompanyProfile, CounterpartyLink, CounterpartyRole
from .importer import parse_companies, read_csv, top_counterparties, without_ambiguous_ids
from .models import Company, Counterparty

BATCH_SIZE = 2000


@dataclass(frozen=True)
class ImportReport:
    companies: int
    counterparties: int
    skipped_ids: frozenset[str] = frozenset()


def import_dataset(companies_csv: Path, payments_csv: Path | None, top_n: int = 3) -> ImportReport:
    """Полностью заменяет компании и их контрагентов данными из CSV кейса."""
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


def get_profile(company_id: str) -> CompanyProfile | None:
    company = Company.objects.prefetch_related("counterparties").filter(pk=company_id).first()
    return to_profile(company) if company else None


def to_profile(company: Company) -> CompanyProfile:
    return CompanyProfile(
        id=company.id,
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
            for counterparty in company.counterparties.all()
        ),
    )

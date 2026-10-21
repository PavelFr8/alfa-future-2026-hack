"""Разбор CSV из материалов кейса: компании и платежи между ними."""

import csv
import heapq
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

from .domain import CounterpartyRole

COMPANIES_FILE = "df_Uid_data_hack.csv"
PAYMENTS_FILE = "df_Uid_payment_hack.csv"

HeapKey = tuple[str, CounterpartyRole]  # (компания, роль контрагента)
HeapItem = tuple[int, str, int]  # (сумма, контрагент, число платежей)


@dataclass(frozen=True)
class CompanyRecord:
    id: str
    org_type: str
    ownership: str
    age_years: str
    eco_stage: str
    okved_code: str
    okved_name: str
    key_owner_mark: bool
    workers_fns: str
    workers_spark: str
    client_type: str
    has_rko: bool
    has_guarantee: bool
    has_credit: bool
    has_leasing: bool
    has_deposit: bool
    has_salary_project: bool
    has_foreign_trade: bool
    trade_countries: tuple[str, ...]
    has_factoring: bool
    revenue: int | None
    group_id: str
    city: str
    region: str


@dataclass(frozen=True)
class CounterpartyRecord:
    company_id: str
    counterparty_id: str
    role: CounterpartyRole
    amount: int
    payments: int


def read_csv(path: Path) -> Iterator[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as file:
        yield from csv.DictReader(file, delimiter=";")


def parse_flag(value: str | None) -> bool:
    # В выгрузке флаги записаны как "1.0" / "0.0".
    try:
        return float(value or 0) > 0
    except ValueError:
        return False


def parse_amount(value: str | None) -> int | None:
    if not value or not value.strip():
        return None
    try:
        return int(float(value))
    except ValueError:
        return None


def parse_countries(value: str | None) -> tuple[str, ...]:
    countries = (part.strip() for part in (value or "").split(","))
    return tuple(dict.fromkeys(country for country in countries if country))


def parse_companies(rows: Iterable[dict[str, str]]) -> Iterator[CompanyRecord]:
    for row in rows:
        company_id = (row.get("SYNTHETIC_U") or "").strip()
        if company_id:
            yield _company_from_row(company_id, row)


def without_ambiguous_ids(
    records: Iterable[CompanyRecord],
) -> tuple[list[CompanyRecord], set[str]]:
    """Убирает id, под которыми в выгрузке записаны разные компании.

    Какая из них настоящая, неизвестно, а платежи по такому id нельзя честно приписать ни одной.
    """
    records = list(records)
    counts = Counter(record.id for record in records)
    ambiguous = {company_id for company_id, count in counts.items() if count > 1}
    return [record for record in records if record.id not in ambiguous], ambiguous


def _company_from_row(company_id: str, row: dict[str, str]) -> CompanyRecord:
    def text(column: str) -> str:
        return (row.get(column) or "").strip()

    return CompanyRecord(
        id=company_id,
        org_type=text("ORG_TYPE"),
        ownership=text("OKFS_NAME"),
        age_years=text("COMPANY_AGE_YEARS_GRADATION"),
        eco_stage=text("ECO_MARK_LABEL"),
        okved_code=text("MAINOKVED_CODE"),
        okved_name=text("MAINOKVED_NAME"),
        key_owner_mark=parse_flag(row.get("NEGATIVEMARK")),
        workers_fns=text("AMOUNT_WORKERS_FNS_GRADATION"),
        workers_spark=text("AMOUNT_WORKERS_SPARK_GRADATION"),
        client_type=text("CL_TYPE"),
        has_rko=parse_flag(row.get("CL_PRODUCT_RKO_MARK")),
        has_guarantee=parse_flag(row.get("CL_PRODUCT_GAR_MARK")),
        has_credit=parse_flag(row.get("CL_PRODUCT_LOA_MARK")),
        has_leasing=parse_flag(row.get("CL_PRODUCT_LEA_MARK")),
        has_deposit=parse_flag(row.get("CL_PRODUCT_DEP_MARK")),
        has_salary_project=parse_flag(row.get("CL_PRODUCT_ZPP_MARK")),
        has_foreign_trade=parse_flag(row.get("FTS_FLAG")),
        trade_countries=parse_countries(row.get("FTS_COUNTRY_NAME")),
        has_factoring=parse_flag(row.get("FACTORING_MARK")),
        revenue=parse_amount(row.get("REVENUE_COMPANY")),
        group_id=text("GROUP_ID"),
        city=text("CITY"),
        region=text("REGION"),
    )


def top_counterparties(
    payments: Iterable[dict[str, str]], company_ids: set[str], top_n: int
) -> list[CounterpartyRecord]:
    """Для каждой компании — top_n крупнейших поставщиков и покупателей по сумме платежей.

    Файл платежей большой (больше миллиона строк), поэтому держим в памяти только
    кучу из top_n записей на компанию и роль.
    """
    heaps: dict[HeapKey, list[HeapItem]] = {}
    for row in payments:
        payer = (row.get("PAYER") or "").strip()
        beneficiary = (row.get("BENEFICIARY") or "").strip()
        amount = parse_amount(row.get("PAY_AMT"))
        if not payer or not beneficiary or payer == beneficiary or not amount:
            continue
        count = parse_amount(row.get("PAY_CNT")) or 0
        if payer in company_ids:
            _keep_largest(
                heaps, (payer, CounterpartyRole.SUPPLIER), (amount, beneficiary, count), top_n
            )
        if beneficiary in company_ids:
            _keep_largest(
                heaps, (beneficiary, CounterpartyRole.CUSTOMER), (amount, payer, count), top_n
            )

    records = []
    for (company_id, role), heap in heaps.items():
        seen = set()
        for amount, counterparty_id, count in sorted(heap, reverse=True):
            if counterparty_id in seen:
                continue
            seen.add(counterparty_id)
            records.append(CounterpartyRecord(company_id, counterparty_id, role, amount, count))
    return records


def _keep_largest(
    heaps: dict[HeapKey, list[HeapItem]], key: HeapKey, item: HeapItem, top_n: int
) -> None:
    heap = heaps.setdefault(key, [])
    if len(heap) < top_n:
        heapq.heappush(heap, item)
    elif item > heap[0]:
        heapq.heapreplace(heap, item)

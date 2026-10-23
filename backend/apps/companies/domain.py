from dataclasses import dataclass, field
from enum import StrEnum

# Порог «крупного бизнеса» из условия кейса, рублей выручки в год.
LARGE_BUSINESS_REVENUE = 15_000_000_000
LARGE_WORKFORCE = frozenset({"101-250", "Более 251"})


def is_large_business(revenue: int | None) -> bool:
    return revenue is not None and revenue > LARGE_BUSINESS_REVENUE


class CounterpartyRole(StrEnum):
    PAYEE = "payee"  # получатель исходящих платежей
    PAYER = "payer"  # плательщик входящих платежей


@dataclass(frozen=True)
class CounterpartyLink:
    company_id: str
    role: CounterpartyRole
    amount: int
    okved_code: str
    okved_name: str


@dataclass(frozen=True)
class CompanyProfile:
    id: str
    okved_code: str
    okved_name: str
    region: str
    revenue: int | None
    workers: str
    has_credit: bool | None
    has_leasing: bool | None
    has_factoring: bool | None
    has_deposit: bool | None
    has_salary_project: bool | None
    has_foreign_trade: bool | None
    trade_countries: tuple[str, ...]
    counterparties: tuple[CounterpartyLink, ...] = ()

    group_id: str = ""
    snapshot_id: str | None = None
    group_status: str = "unknown_missing_data"
    sector_exposure: tuple[dict, ...] = ()
    data_quality: dict = field(default_factory=dict)

    @property
    def is_large(self) -> bool:
        return is_large_business(self.revenue)

    @property
    def has_large_workforce(self) -> bool:
        return self.workers in LARGE_WORKFORCE

    @property
    def uses_borrowed_money(self) -> bool:
        return self.has_credit or self.has_leasing or self.has_factoring

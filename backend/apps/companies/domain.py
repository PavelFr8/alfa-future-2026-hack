from dataclasses import dataclass
from enum import StrEnum

# Порог «крупного бизнеса» из условия кейса, рублей выручки в год.
LARGE_BUSINESS_REVENUE = 15_000_000_000
LARGE_WORKFORCE = frozenset({"101-250", "Более 251"})


def is_large_business(revenue: int | None) -> bool:
    return revenue is not None and revenue >= LARGE_BUSINESS_REVENUE


class CounterpartyRole(StrEnum):
    SUPPLIER = "supplier"  # компания платит контрагенту
    CUSTOMER = "customer"  # контрагент платит компании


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
    has_credit: bool
    has_leasing: bool
    has_factoring: bool
    has_deposit: bool
    has_salary_project: bool
    has_foreign_trade: bool
    trade_countries: tuple[str, ...]
    counterparties: tuple[CounterpartyLink, ...] = ()

    @property
    def is_large(self) -> bool:
        return is_large_business(self.revenue)

    @property
    def has_large_workforce(self) -> bool:
        return self.workers in LARGE_WORKFORCE

    @property
    def uses_borrowed_money(self) -> bool:
        return self.has_credit or self.has_leasing or self.has_factoring

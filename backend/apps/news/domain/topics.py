from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum


class TopicKind(StrEnum):
    MACRO = "macro"
    INDUSTRY = "industry"
    TRADE = "trade"
    REGION = "region"
    QUERY = "query"


class Freshness(StrEnum):
    FRESH = "fresh"
    STALE = "stale"
    MISSING = "missing"


@dataclass(frozen=True)
class TopicSpec:
    """Тема новостей — ключ кэша парсера: что искать и под каким именем хранить."""

    id: str
    kind: TopicKind
    title: str
    queries: tuple[str, ...]


@dataclass(frozen=True)
class TopicMatch:
    """Тема, подобранная для компании: насколько важна и по каким признакам выбрана."""

    spec: TopicSpec
    weight: float
    matched_by: tuple[str, ...]


def freshness(fetched_at: datetime | None, now: datetime, ttl: timedelta) -> Freshness:
    if fetched_at is None:
        return Freshness.MISSING
    return Freshness.FRESH if now - fetched_at < ttl else Freshness.STALE

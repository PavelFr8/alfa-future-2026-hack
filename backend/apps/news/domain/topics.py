import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

# Слово начинается там, где перед ним нет буквы или цифры: «ставк» найдётся в «ставка»,
# но не в «доставка».
WORD_START = r"(?<![0-9a-zа-я])"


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
    # Начала слов, без которых заметка не про тему: «хлеб» — «хлебозавод», «хлеба». Источник
    # находит запрос и в тексте, поэтому в тему попадает только то, что про неё в заголовке.
    # Пусто — берём всё, что нашёл источник.
    title_words: tuple[str, ...] = ()

    def covers(self, title: str) -> bool:
        if not self.title_words:
            return True
        text = title.lower().replace("ё", "е")
        return any(re.search(WORD_START + re.escape(word), text) for word in self.title_words)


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

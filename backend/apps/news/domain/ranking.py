"""Насколько событие важно для компании: тема, свежесть, источник и охват."""

import math
from collections.abc import Collection
from datetime import datetime

TRUSTED_DOMAINS = frozenset(
    {
        "interfax.ru", "tass.ru", "rbc.ru", "vedomosti.ru", "kommersant.ru", "ria.ru",
        "cbr.ru", "minfin.gov.ru", "economy.gov.ru", "government.ru", "rg.ru", "iz.ru",
        "expert.ru", "forbes.ru", "frankmedia.ru", "banki.ru", "finam.ru", "bfm.ru", "tks.ru",
    }
)  # fmt: skip
UNKNOWN_SOURCE_WEIGHT = 0.7
RECENCY_HALF_LIFE_DAYS = 7  # через неделю вес новости падает вдвое
# Охват растёт с числом изданий, но всё медленнее: 2 издания — ×1,25, 8 — ×1,75, 32 — ×2,25.
# Так событие, о котором написали все, обходит заметку одного сайта даже в менее важной теме.
COVERAGE_BONUS = 0.25


def source_weight(domain: str) -> float:
    host = domain.lower().removeprefix("www.")
    trusted = any(host == known or host.endswith("." + known) for known in TRUSTED_DOMAINS)
    return 1.0 if trusted else UNKNOWN_SOURCE_WEIGHT


def recency_weight(published_at: datetime, now: datetime) -> float:
    age_days = max((now - published_at).total_seconds() / 86_400, 0)
    return 0.5 ** (age_days / RECENCY_HALF_LIFE_DAYS)


def relevance_score(
    *,
    topic_weight: float,
    published_at: datetime,
    now: datetime,
    source_domains: Collection[str],
) -> float:
    """source_domains — сайты всех изданий, написавших о событии. Доверие — по лучшему из них:
    если о событии написал Интерфакс, перепечатка в блоге его не обесценивает."""
    outlets = len(set(source_domains)) or 1
    trust = max(map(source_weight, source_domains), default=UNKNOWN_SOURCE_WEIGHT)
    coverage = 1 + COVERAGE_BONUS * math.log2(outlets)
    return round(topic_weight * recency_weight(published_at, now) * trust * coverage, 4)

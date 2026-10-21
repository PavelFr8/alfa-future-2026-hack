"""Насколько статья важна для компании: тема, свежесть, источник и охват."""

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
EXTRA_SOURCE_BONUS = 0.1  # за каждое следующее издание, написавшее о том же
MAX_EXTRA_SOURCES = 5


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
    source_domain: str,
    cluster_size: int,
) -> float:
    coverage = 1 + EXTRA_SOURCE_BONUS * min(cluster_size - 1, MAX_EXTRA_SOURCES)
    score = (
        topic_weight * recency_weight(published_at, now) * source_weight(source_domain) * coverage
    )
    return round(score, 4)

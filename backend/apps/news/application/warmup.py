"""Прогрев кэша: держим свежими все темы, которые нужны компаниям из данных.

Тем немного, потому что они у компаний общие: на 85 тысяч компаний кейса их около 300 —
макро, отрасли, страны внешней торговли и регионы. Поэтому кэш можно держать свежим целиком,
и клиент почти никогда не ждёт первого поиска: нагрузка на источник растёт с числом тем,
а не с числом клиентов.
"""

import logging
from collections import Counter
from collections.abc import Callable
from concurrent.futures import Executor, Future
from dataclasses import dataclass

from django.db.models import Count

from apps.companies.models import Company

from ..domain.articles import EnrichStatus
from ..domain.catalog import (
    INDUSTRIES,
    MACRO_TOPICS,
    MAX_TRADE_COUNTRIES,
    catalog_industry,
    industry_topic,
    region_topic,
    trade_topic,
)
from ..domain.topics import TopicSpec
from ..models import Article
from .refresh import RefreshOutcome, RefreshStatus, TopicRefresher

logger = logging.getLogger(__name__)

ENRICH_PER_TOPIC = 5
WARMUP_PRIORITY = 1  # ниже любого запроса пользователя
# Темы берутся пачками, и перед каждой пачкой прогрев проверяет, не пора ли остановиться.
BATCH_SIZE = 6


@dataclass(frozen=True)
class WarmupReport:
    outcomes: tuple[RefreshOutcome, ...]
    queued_for_text: int
    stopped: bool = False  # прогрев прервали, остальные темы — в следующий раз

    def summary(self) -> str:
        statuses = Counter(outcome.status for outcome in self.outcomes)
        new_articles = sum(outcome.new_articles for outcome in self.outcomes)
        return (
            f"тем {len(self.outcomes)}: обновлено {statuses[RefreshStatus.REFRESHED]}, "
            f"свежих {statuses[RefreshStatus.FRESH]}, грузит другой процесс "
            f"{statuses[RefreshStatus.BUSY]}, с ошибкой {statuses[RefreshStatus.FAILED]}; "
            f"новых статей {new_articles}, в очереди на текст {self.queued_for_text}"
        )


def build_warmup_plan(limit: int | None = None) -> list[TopicSpec]:
    """Все темы компаний из данных: сначала нужные многим компаниям, потом редкие."""
    demand: Counter[str] = Counter()
    specs: dict[str, TopicSpec] = {}

    def need(spec: TopicSpec, companies: int) -> None:
        specs.setdefault(spec.id, spec)
        demand[spec.id] += companies

    companies = Company.objects.order_by()
    for spec in MACRO_TOPICS.values():
        need(spec, companies.count())
    by_industry = companies.values_list("okved_code", "okved_name").annotate(n=Count("pk"))
    for okved_code, okved_name, count in by_industry:
        need(industry_topic(okved_code, okved_name), count)
    by_region = companies.exclude(region="").values_list("region").annotate(n=Count("pk"))
    for region, count in by_region:
        need(region_topic(region), count)
    trading = companies.filter(has_foreign_trade=True).values_list("trade_countries", flat=True)
    for countries in trading:
        for country in countries[:MAX_TRADE_COUNTRIES]:
            need(trade_topic(country), 1)
    # Отрасли контрагентов берутся из того же словаря, поэтому он нужен целиком — в конце плана.
    for okved_code in INDUSTRIES:
        need(catalog_industry(okved_code), 0)
    return [specs[topic_id] for topic_id, _ in demand.most_common(limit)]


class Warmup:
    def __init__(self, refresher: TopicRefresher, executor: Executor) -> None:
        self._refresher = refresher
        self._executor = executor

    def run(
        self,
        plan: list[TopicSpec],
        enrich_per_topic: int = ENRICH_PER_TOPIC,
        paused: Callable[[], bool] = lambda: False,
    ) -> WarmupReport:
        """Обновляет устаревшие темы плана; свежие пропускает почти даром.

        paused говорит, что прогрев пора прервать. Например, основной источник недоступен,
        и темы получили бы вместо месяца новостей только ленты изданий за сутки.
        """
        outcomes: list[RefreshOutcome] = []
        stopped = False
        for start in range(0, len(plan), BATCH_SIZE):
            if paused():
                stopped = True
                break
            batch = plan[start : start + BATCH_SIZE]
            futures = [self._executor.submit(self._refresher.refresh, spec) for spec in batch]
            for spec, future in zip(batch, futures, strict=True):
                outcomes.append(_outcome(spec, future))
        refreshed = [o.topic_id for o in outcomes if o.status is RefreshStatus.REFRESHED]
        queued = sum(_queue_newest_articles(topic_id, enrich_per_topic) for topic_id in refreshed)
        return WarmupReport(outcomes=tuple(outcomes), queued_for_text=queued, stopped=stopped)


def _outcome(spec: TopicSpec, future: Future) -> RefreshOutcome:
    try:
        return future.result()
    except Exception as error:
        # Одна сломанная тема не должна останавливать прогрев остальных.
        logger.exception("Прогрев темы %s упал", spec.id)
        return RefreshOutcome(spec.id, RefreshStatus.FAILED, error=str(error))


def _queue_newest_articles(topic_id: str, limit: int) -> int:
    newest = (
        Article.objects.filter(
            topics__id=topic_id, enrich_status=EnrichStatus.PENDING, enrich_priority=0
        )
        .order_by("-published_at")
        .values_list("pk", flat=True)[:limit]
    )
    return Article.objects.filter(pk__in=list(newest)).update(enrich_priority=WARMUP_PRIORITY)

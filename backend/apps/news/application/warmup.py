"""Прогрев кэша: заранее загружаем темы, которые точно понадобятся в первых запросах."""

import logging
from collections import Counter
from concurrent.futures import Executor
from dataclasses import dataclass

from django.db.models import QuerySet

from apps.companies.domain import LARGE_BUSINESS_REVENUE
from apps.companies.models import Company

from ..domain.articles import EnrichStatus
from ..domain.catalog import MACRO_TOPICS, industry_topic, trade_topic
from ..domain.topics import TopicSpec
from ..models import Article
from .refresh import RefreshOutcome, RefreshStatus, TopicRefresher

logger = logging.getLogger(__name__)

WARMUP_INDUSTRIES = 8
WARMUP_COUNTRIES = 4
ENRICH_PER_TOPIC = 5
WARMUP_PRIORITY = 1  # ниже любого запроса пользователя


@dataclass(frozen=True)
class WarmupReport:
    outcomes: tuple[RefreshOutcome, ...]
    queued_for_text: int


def build_warmup_plan(
    industries: int = WARMUP_INDUSTRIES, countries: int = WARMUP_COUNTRIES
) -> list[TopicSpec]:
    """Макротемы, отрасли крупных и самых частых компаний, главные страны внешней торговли.

    План считается по загруженным компаниям, поэтому подстраивается под датасет.
    """
    plan = [*MACRO_TOPICS.values(), *_top_industries(industries), *_top_countries(countries)]
    return list({spec.id: spec for spec in plan}.values())


def _top_industries(limit: int) -> list[TopicSpec]:
    # Половину мест отдаём отраслям крупного бизнеса — целевой аудитории кейса.
    from apps.datasets.context import active_snapshot
    from apps.payments.models import CompanyStats

    snapshot = active_snapshot()
    candidates = Company.objects.filter(revenue__gt=LARGE_BUSINESS_REVENUE)
    if snapshot:
        candidates = Company.objects.filter(
            pk__in=CompanyStats.objects.filter(
                snapshot=snapshot, group_status="confirmed_large"
            ).values("company_id")
        )
    large = _industries_by_popularity(candidates)
    chosen = {spec.id: spec for spec in large[: (limit + 1) // 2]}
    for spec in _industries_by_popularity(Company.objects.all()):
        if len(chosen) >= limit:
            break
        chosen.setdefault(spec.id, spec)
    return list(chosen.values())


def _industries_by_popularity(companies: QuerySet[Company]) -> list[TopicSpec]:
    counts: Counter[str] = Counter()
    specs: dict[str, TopicSpec] = {}
    for okved_code, okved_name in companies.values_list("okved_code", "okved_name"):
        spec = industry_topic(okved_code, okved_name)
        counts[spec.id] += 1
        specs.setdefault(spec.id, spec)
    return [specs[topic_id] for topic_id, _ in counts.most_common()]


def _top_countries(limit: int) -> list[TopicSpec]:
    counts: Counter[str] = Counter()
    trading = Company.objects.filter(has_foreign_trade=True)
    for countries in trading.values_list("trade_countries", flat=True):
        counts.update(countries)
    return [trade_topic(country) for country, _ in counts.most_common(limit)]


class Warmup:
    def __init__(self, refresher: TopicRefresher, executor: Executor) -> None:
        self._refresher = refresher
        self._executor = executor

    def run(self, plan: list[TopicSpec], enrich_per_topic: int = ENRICH_PER_TOPIC) -> WarmupReport:
        futures = [self._executor.submit(self._refresher.refresh, spec) for spec in plan]
        outcomes = []
        for spec, future in zip(plan, futures, strict=True):
            try:
                outcomes.append(future.result())
            except Exception as error:
                # Одна сломанная тема не должна останавливать прогрев остальных.
                logger.exception("Прогрев темы %s упал", spec.id)
                outcomes.append(RefreshOutcome(spec.id, RefreshStatus.FAILED, error=str(error)))
        queued = sum(_queue_newest_articles(spec.id, enrich_per_topic) for spec in plan)
        return WarmupReport(outcomes=tuple(outcomes), queued_for_text=queued)


def _queue_newest_articles(topic_id: str, limit: int) -> int:
    newest = (
        Article.objects.filter(
            topics__id=topic_id, enrich_status=EnrichStatus.PENDING, enrich_priority=0
        )
        .order_by("-published_at")
        .values_list("pk", flat=True)[:limit]
    )
    return Article.objects.filter(pk__in=list(newest)).update(enrich_priority=WARMUP_PRIORITY)

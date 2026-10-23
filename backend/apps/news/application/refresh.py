"""Загрузка свежих новостей по теме в базу."""

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import StrEnum

from django.db import transaction
from django.db.models import Q

from ..config import ParserSettings
from ..domain.articles import RawArticle, article_id, make_lead, story_id
from ..domain.dedup import STORY_WINDOW, ClusterIndex, title_tokens
from ..domain.topics import Freshness, TopicSpec, freshness
from ..models import Article, ArticleTopic, Topic
from .executors import release_connection
from .ports import Clock, NewsSource, SourceError

logger = logging.getLogger(__name__)

# Повторную загрузку начинаем на день раньше: источники иногда добавляют статьи задним числом.
RELOAD_OVERLAP = timedelta(days=1)


class RefreshStatus(StrEnum):
    REFRESHED = "refreshed"
    FRESH = "fresh"  # тема и так свежая
    BUSY = "busy"  # тему прямо сейчас обновляет другой запрос или процесс
    FAILED = "failed"


@dataclass(frozen=True)
class RefreshOutcome:
    topic_id: str
    status: RefreshStatus
    new_articles: int = 0
    error: str = ""


def save_topic(spec: TopicSpec) -> Topic:
    """Создаёт тему в базе или обновляет название и запросы, если каталог поменялся."""
    topic, created = Topic.objects.get_or_create(
        pk=spec.id,
        defaults={"kind": spec.kind, "title": spec.title, "queries": list(spec.queries)},
    )
    if not created and (topic.title, topic.queries) != (spec.title, list(spec.queries)):
        topic.title, topic.queries = spec.title, list(spec.queries)
        topic.save(update_fields=["title", "queries"])
    return topic


class TopicRefresher:
    def __init__(self, source: NewsSource, clock: Clock, settings: ParserSettings) -> None:
        self._source = source
        self._clock = clock
        self._settings = settings

    def refresh(self, spec: TopicSpec) -> RefreshOutcome:
        topic = save_topic(spec)
        now = self._clock.now()
        if freshness(topic.fetched_at, now, self._settings.topic_ttl) is Freshness.FRESH:
            return RefreshOutcome(spec.id, RefreshStatus.FRESH)
        if not self._claim(spec.id, now):
            return RefreshOutcome(spec.id, RefreshStatus.BUSY)

        try:
            found, created, errors = self._load(spec, self._start_date(topic, now), now)
        except Exception:
            # Неожиданная ошибка не должна держать тему «занятой» до конца аренды.
            Topic.objects.filter(pk=spec.id).update(refreshing_until=None)
            raise

        error = "; ".join(errors)
        if errors and not found:
            Topic.objects.filter(pk=spec.id).update(refreshing_until=None, last_error=error)
            logger.warning("Тема %s не загрузилась: %s", spec.id, error)
            return RefreshOutcome(spec.id, RefreshStatus.FAILED, error=error)

        Topic.objects.filter(pk=spec.id).update(
            fetched_at=now, refreshing_until=None, last_error=error
        )
        logger.info("Тема %s: найдено %d, новых %d", spec.id, found, created)
        return RefreshOutcome(spec.id, RefreshStatus.REFRESHED, new_articles=created)

    def _claim(self, topic_id: str, now: datetime) -> bool:
        """Берём тему в работу, только если её сейчас не обновляет кто-то другой."""
        free = Q(refreshing_until__isnull=True) | Q(refreshing_until__lt=now)
        claimed = Topic.objects.filter(free, pk=topic_id).update(
            refreshing_until=now + self._settings.refresh_lease
        )
        return claimed == 1

    def _start_date(self, topic: Topic, now: datetime) -> date:
        window_start = (now - timedelta(days=self._settings.window_days)).date()
        # После ошибки часть периода могла не загрузиться, поэтому берём его целиком.
        if topic.fetched_at is None or topic.last_error:
            return window_start
        return max(window_start, (topic.fetched_at - RELOAD_OVERLAP).date())

    def _load(self, spec: TopicSpec, date_from: date, now: datetime) -> tuple[int, int, list[str]]:
        """Сохраняет выдачу страницу за страницей: пока листаются старые страницы, свежие
        статьи уже в базе, и поиск, которому некогда ждать, их видит. В тему попадают только
        заметки, заголовок которых про неё (TopicSpec.covers).

        Возвращает, сколько статей про тему нашлось, сколько из них новых, и ошибки запросов.
        """
        found = created = 0
        errors = []
        for query in spec.queries:
            try:
                release_connection()
                for page in self._source.pages(query, date_from, now.date()):
                    about_topic = [raw for raw in page if spec.covers(raw.title)]
                    found += len(about_topic)
                    if about_topic:
                        created += self._save_articles(spec.id, about_topic, now)
                    # Глубокие страницы ждут, пока пройдут первые страницы других тем: аренда
                    # не должна истечь посреди загрузки, иначе тему возьмёт второй процесс.
                    self._extend_lease(spec.id)
                    release_connection()
            except SourceError as error:
                errors.append(str(error))
        return found, created, errors

    def _extend_lease(self, topic_id: str) -> None:
        lease_until = self._clock.now() + self._settings.refresh_lease
        Topic.objects.filter(pk=topic_id).update(refreshing_until=lease_until)

    def _save_articles(self, topic_id: str, found: list[RawArticle], now: datetime) -> int:
        by_id: dict[str, RawArticle] = {}
        for raw in found:
            by_id.setdefault(article_id(raw.source_link), raw)
        known_ids = set(Article.objects.filter(pk__in=by_id).values_list("pk", flat=True))
        new = sorted(
            ((new_id, raw) for new_id, raw in by_id.items() if new_id not in known_ids),
            key=lambda item: item[1].published_at,
        )

        stories = _nearby_stories([raw for _, raw in new])
        articles = []
        for new_id, raw in new:
            tokens = title_tokens(raw.title)
            cluster_id = stories.find(tokens, raw.published_at) or story_id(new_id)
            stories.add(cluster_id, tokens, raw.published_at)
            articles.append(
                Article(
                    id=new_id,
                    source_link=raw.source_link,
                    title=raw.title,
                    source_name=raw.source_name,
                    source_domain=raw.source_domain,
                    published_at=raw.published_at,
                    fetched_at=now,
                    cluster_id=cluster_id,
                    lead=make_lead(raw.summary),
                )
            )

        with transaction.atomic():
            Article.objects.bulk_create(articles, ignore_conflicts=True)
            ArticleTopic.objects.bulk_create(
                [ArticleTopic(article_id=found_id, topic_id=topic_id) for found_id in by_id],
                ignore_conflicts=True,
            )
        return len(articles)


def _nearby_stories(new: list[RawArticle]) -> ClusterIndex:
    """События из базы, к которым могут относиться новые статьи: всё, что вышло рядом по времени."""
    stories = ClusterIndex()
    if not new:
        return stories
    start = min(raw.published_at for raw in new) - STORY_WINDOW
    end = max(raw.published_at for raw in new) + STORY_WINDOW
    nearby = Article.objects.filter(published_at__range=(start, end))
    for cluster_id, title, published_at in nearby.values_list(
        "cluster_id", "title", "published_at"
    ):
        stories.add(cluster_id, title_tokens(title), published_at)
    return stories

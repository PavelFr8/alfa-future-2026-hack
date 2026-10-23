"""Поиск новостей для компании, тем или ключевых слов — главный сценарий парсера."""

import logging
import time
import uuid
from collections import defaultdict
from collections.abc import Callable
from concurrent.futures import Executor, wait
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta

from apps.companies.domain import CompanyProfile

from ..config import ParserSettings
from ..domain.articles import EnrichStatus
from ..domain.catalog import derive_topics, keyword_topic, topic_by_id
from ..domain.ranking import relevance_score
from ..domain.topics import Freshness, TopicKind, TopicMatch, TopicSpec, freshness
from ..models import Article, ArticleTopic, ToolCall, Topic
from .ports import Clock
from .refresh import RefreshStatus, TopicRefresher

logger = logging.getLogger(__name__)

MAX_ALSO_REPORTED_BY = 5
# Ранжируем только самые свежие статьи периода, чтобы не тащить в память весь месяц.
MAX_CANDIDATES = 1000


class CompanyNotFound(Exception):
    pass


class UnknownTopic(Exception):
    pass


@dataclass(frozen=True)
class SearchQuery:
    company_id: str | None = None
    topic_ids: tuple[str, ...] = ()
    keywords: tuple[str, ...] = ()
    date_from: date | None = None
    date_to: date | None = None
    limit: int = 20
    include_text: bool = False
    caller: str = "api"
    # Сколько ждать загрузку устаревших тем; по умолчанию — NEWS_SEARCH_BUDGET_SECONDS.
    wait_seconds: float | None = None


@dataclass(frozen=True)
class TopicState:
    id: str
    kind: str
    title: str
    weight: float
    matched_by: tuple[str, ...]
    freshness: Freshness
    fetched_at: datetime | None
    from_cache: bool  # тема не загружалась в этом запросе
    pending: bool  # загрузка не успела к ответу и продолжается в фоне
    last_error: str


@dataclass(frozen=True)
class Outlet:
    name: str
    domain: str


@dataclass(frozen=True)
class FoundArticle:
    """Событие в выдаче: самая свежая статья о нём и остальные издания, написавшие то же."""

    id: str
    cluster_id: str
    cluster_size: int
    title: str
    lead: str
    text: str | None
    url: str | None
    source_link: str
    source: Outlet
    also_reported_by: tuple[Outlet, ...]
    published_at: datetime
    enrich_status: str
    topic_ids: tuple[str, ...]
    score: float
    matched_by: tuple[str, ...]


@dataclass(frozen=True)
class SearchResult:
    request_id: str
    company_id: str | None
    as_of: datetime
    date_from: date
    date_to: date
    partial: bool
    pending_topics: tuple[str, ...]
    topics: tuple[TopicState, ...]
    articles: tuple[FoundArticle, ...]


class NewsSearch:
    def __init__(
        self,
        *,
        refresher: TopicRefresher,
        executor: Executor,
        clock: Clock,
        settings: ParserSettings,
        get_profile: Callable[[str], CompanyProfile | None],
    ) -> None:
        self._refresher = refresher
        self._executor = executor
        self._clock = clock
        self._settings = settings
        self._get_profile = get_profile

    def search(self, query: SearchQuery) -> SearchResult:
        started = time.monotonic()
        now = self._clock.now()
        matches = self.resolve_topics(query)
        wait_seconds = query.wait_seconds or self._settings.search_budget_seconds
        loading, pending, failed = self._refresh_stale_topics(matches, now, wait_seconds)
        date_from, date_to = self._period(query, now)
        articles = self._find_articles(matches, date_from, date_to, now, query)
        self._queue_for_text(articles, now)

        result = SearchResult(
            request_id=uuid.uuid4().hex,
            company_id=query.company_id,
            as_of=now,
            date_from=date_from,
            date_to=date_to,
            partial=bool(pending or failed),
            pending_topics=tuple(sorted(pending)),
            topics=self.topic_states(matches, loading=loading, pending=pending),
            articles=tuple(articles),
        )
        self._log(query, result, started)
        return result

    def resolve_topics(self, query: SearchQuery) -> list[TopicMatch]:
        matches: dict[str, TopicMatch] = {}
        if query.company_id:
            profile = self._get_profile(query.company_id)
            if profile is None:
                raise CompanyNotFound(query.company_id)
            matches.update((match.spec.id, match) for match in derive_topics(profile))
        for topic_id in query.topic_ids:
            spec = topic_by_id(topic_id) or _saved_topic(topic_id)
            if spec is None:
                raise UnknownTopic(topic_id)
            matches[spec.id] = TopicMatch(spec, 1.0, (f"topic={topic_id}",))
        for keywords in query.keywords:
            spec = keyword_topic(keywords)
            matches[spec.id] = TopicMatch(spec, 1.0, (f"keywords={spec.title}",))
        return list(matches.values())

    def topic_states(
        self,
        matches: list[TopicMatch],
        loading: set[str] = frozenset(),
        pending: set[str] = frozenset(),
    ) -> tuple[TopicState, ...]:
        now = self._clock.now()
        saved = Topic.objects.in_bulk([match.spec.id for match in matches])
        states = []
        for match in matches:
            topic = saved.get(match.spec.id)
            fetched_at = topic.fetched_at if topic else None
            states.append(
                TopicState(
                    id=match.spec.id,
                    kind=match.spec.kind,
                    title=match.spec.title,
                    weight=match.weight,
                    matched_by=match.matched_by,
                    freshness=freshness(fetched_at, now, self._settings.topic_ttl),
                    fetched_at=fetched_at,
                    from_cache=match.spec.id not in loading,
                    pending=match.spec.id in pending,
                    last_error=topic.last_error if topic else "",
                )
            )
        return tuple(states)

    def _refresh_stale_topics(
        self, matches: list[TopicMatch], now: datetime, wait_seconds: float
    ) -> tuple[set[str], set[str], set[str]]:
        """Догружает устаревшие темы, но ждёт не дольше бюджета: остальное доедет в фоне.

        Возвращает темы, которые грузились, ещё грузятся и не загрузились.
        """
        fetched = dict(
            Topic.objects.filter(pk__in=[m.spec.id for m in matches]).values_list(
                "pk", "fetched_at"
            )
        )
        stale = [
            match.spec
            for match in matches
            if freshness(fetched.get(match.spec.id), now, self._settings.topic_ttl)
            is not Freshness.FRESH
        ]
        futures = {self._executor.submit(self._refresher.refresh, spec): spec.id for spec in stale}
        done, not_done = wait(futures, timeout=wait_seconds)

        pending = {futures[future] for future in not_done}
        failed = set()
        for future in done:
            topic_id = futures[future]
            if future.exception():
                logger.error("Тема %s упала при загрузке", topic_id, exc_info=future.exception())
                failed.add(topic_id)
            elif future.result().status is RefreshStatus.BUSY:
                pending.add(topic_id)  # её прямо сейчас грузит другой запрос или worker
            elif future.result().status is RefreshStatus.FAILED:
                failed.add(topic_id)
        return {spec.id for spec in stale}, pending, failed

    def oldest_allowed_date(self) -> date:
        """Самый ранний день, за который у парсера есть новости (по местному времени)."""
        return self._local_today() - timedelta(days=self._settings.window_days)

    def _local_today(self) -> date:
        return self._clock.now().astimezone(self._settings.timezone).date()

    def _period(self, query: SearchQuery, now: datetime) -> tuple[date, date]:
        window_start = self.oldest_allowed_date()
        date_from = max(query.date_from or window_start, window_start)
        return date_from, query.date_to or self._local_today()

    def _find_articles(
        self,
        matches: list[TopicMatch],
        date_from: date,
        date_to: date,
        now: datetime,
        query: SearchQuery,
    ) -> list[FoundArticle]:
        match_by_topic = {match.spec.id: match for match in matches}
        midnight = datetime.min.time()
        start = datetime.combine(date_from, midnight, tzinfo=self._settings.timezone)
        end = datetime.combine(
            date_to + timedelta(days=1), midnight, tzinfo=self._settings.timezone
        )
        candidates = list(
            Article.objects.filter(
                topics__in=list(match_by_topic), published_at__gte=start, published_at__lt=end
            )
            .distinct()
            .defer("text")
            .order_by("-published_at")[:MAX_CANDIDATES]
        )
        links = ArticleTopic.objects.filter(
            article_id__in=[article.pk for article in candidates], topic_id__in=list(match_by_topic)
        ).values_list("article_id", "topic_id")
        topics_by_article: dict[str, set[str]] = defaultdict(set)
        for found_id, topic_id in links:
            topics_by_article[found_id].add(topic_id)

        stories: dict[str, list[Article]] = defaultdict(list)
        for article in candidates:
            stories[article.cluster_id].append(article)

        found = [
            _describe_story(members, topics_by_article, match_by_topic, now)
            for members in stories.values()
        ]
        found.sort(key=lambda article: (article.score, article.published_at), reverse=True)
        top = found[: query.limit]
        return _with_text(top) if query.include_text else top

    def _queue_for_text(self, articles: list[FoundArticle], now: datetime) -> None:
        """Первые статьи выдачи скорее всего откроют — просим worker скачать их текст."""
        waiting = [
            article.id
            for article in articles[: self._settings.enrich_top_n]
            if article.enrich_status == EnrichStatus.PENDING
        ]
        Article.objects.filter(pk__in=waiting, enrich_status=EnrichStatus.PENDING).update(
            enrich_priority=int(now.timestamp())
        )

    def _log(self, query: SearchQuery, result: SearchResult, started: float) -> None:
        ToolCall.objects.create(
            caller=query.caller,
            tool="search_news",
            params={
                "company_id": query.company_id,
                "topic_ids": list(query.topic_ids),
                "keywords": list(query.keywords),
                "date_from": result.date_from.isoformat(),
                "date_to": result.date_to.isoformat(),
                "limit": query.limit,
                "include_text": query.include_text,
            },
            result_ids=[article.id for article in result.articles],
            duration_ms=int((time.monotonic() - started) * 1000),
        )


def _saved_topic(topic_id: str) -> TopicSpec | None:
    topic = Topic.objects.filter(pk=topic_id).first()
    if topic is None:
        return None
    return TopicSpec(topic.id, TopicKind(topic.kind), topic.title, tuple(topic.queries))


def _describe_story(
    members: list[Article],
    topics_by_article: dict[str, set[str]],
    match_by_topic: dict[str, TopicMatch],
    now: datetime,
) -> FoundArticle:
    members.sort(key=lambda article: article.published_at, reverse=True)
    main = members[0]
    topic_ids = sorted(
        {topic_id for member in members for topic_id in topics_by_article[member.id]}
    )
    best_match = max((match_by_topic[topic_id] for topic_id in topic_ids), key=lambda m: m.weight)
    other_outlets = dict.fromkeys(
        Outlet(member.source_name, member.source_domain)
        for member in members[1:]
        if member.source_name != main.source_name
    )
    return FoundArticle(
        id=main.id,
        cluster_id=main.cluster_id,
        cluster_size=len(members),
        title=main.title,
        lead=main.lead,
        text=None,
        url=main.url or None,
        source_link=main.source_link,
        source=Outlet(main.source_name, main.source_domain),
        also_reported_by=tuple(other_outlets)[:MAX_ALSO_REPORTED_BY],
        published_at=main.published_at,
        enrich_status=main.enrich_status,
        topic_ids=tuple(topic_ids),
        score=relevance_score(
            topic_weight=best_match.weight,
            published_at=main.published_at,
            now=now,
            source_domain=main.source_domain,
            cluster_size=len(members),
        ),
        matched_by=best_match.matched_by,
    )


def _with_text(articles: list[FoundArticle]) -> list[FoundArticle]:
    texts = dict(Article.objects.filter(pk__in=[a.id for a in articles]).values_list("pk", "text"))
    return [replace(article, text=texts.get(article.id) or None) for article in articles]

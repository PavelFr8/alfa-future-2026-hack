"""Сборка парсера из настоящих адаптеров. Тесты подменяют его через use_parser()."""

from concurrent.futures import Executor
from dataclasses import dataclass
from datetime import datetime
from functools import cache

import httpx
from django.utils import timezone

from apps.companies.services import get_profile

from .application.enrichment import ArticleEnricher
from .application.executors import DatabaseThreadPool
from .application.fallback import FallbackSource
from .application.ports import ArticleFetcher, Clock, NewsSource
from .application.refresh import TopicRefresher
from .application.search import NewsSearch
from .application.warmup import Warmup
from .config import ParserSettings, load_parser_settings
from .infrastructure.article_fetcher import GoogleNewsArticleFetcher
from .infrastructure.google_news import GoogleNewsSource
from .infrastructure.rss_feeds import RssFeedsSource

# Часть сайтов не отдаёт страницу без браузерного User-Agent.
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0 Safari/537.36"
)
# Недоступный сайт должен выясняться быстро, а не через полный таймаут запроса.
CONNECT_TIMEOUT_SECONDS = 5
# Потоки: поиск догружает темы запроса параллельно, worker качает тексты статей,
# прогрев идёт не спеша, чтобы Google не начал отвечать 429.
SEARCH_THREADS = 8
ENRICH_THREADS = 3
WARMUP_THREADS = 3


class SystemClock:
    def now(self) -> datetime:
        return timezone.now()


@dataclass(frozen=True)
class NewsParser:
    settings: ParserSettings
    clock: Clock
    source: NewsSource
    refresher: TopicRefresher
    search: NewsSearch
    enricher: ArticleEnricher
    warmup: Warmup
    background: Executor  # для задач, которые не должны держать HTTP-запрос

    @property
    def using_backup_source(self) -> bool:
        return isinstance(self.source, FallbackSource) and self.source.using_backup


def build_parser(
    *,
    source: NewsSource,
    fetcher: ArticleFetcher,
    clock: Clock,
    settings: ParserSettings,
    executor: Executor | None = None,
) -> NewsParser:
    """Без executor у каждого сценария свой пул потоков; тесты передают один синхронный."""

    def pool(threads: int) -> Executor:
        return executor or DatabaseThreadPool(threads)

    refresher = TopicRefresher(source, clock, settings)
    search = NewsSearch(
        refresher=refresher,
        executor=pool(SEARCH_THREADS),
        clock=clock,
        settings=settings,
        get_profile=get_profile,
    )
    return NewsParser(
        settings=settings,
        clock=clock,
        source=source,
        refresher=refresher,
        search=search,
        enricher=ArticleEnricher(fetcher, clock, pool(ENRICH_THREADS)),
        warmup=Warmup(refresher, pool(WARMUP_THREADS)),
        background=pool(1),
    )


_replacement: NewsParser | None = None


def get_parser() -> NewsParser:
    return _replacement or _default_parser()


def use_parser(parser: NewsParser | None) -> None:
    """Подменяет парсер (в тестах); None возвращает настоящий."""
    global _replacement
    _replacement = parser


@cache
def _default_parser() -> NewsParser:
    settings = load_parser_settings()
    client = httpx.Client(
        timeout=httpx.Timeout(settings.http_timeout_seconds, connect=CONNECT_TIMEOUT_SECONDS),
        headers={"User-Agent": USER_AGENT},
        # Один повтор при обрыве соединения: сайты изданий иногда сбрасывают первое.
        transport=httpx.HTTPTransport(retries=1),
    )
    # Google News в России заблокирован: без VPN работают только ленты изданий.
    source = FallbackSource(
        primary=GoogleNewsSource(client, window_days=settings.source_window_days),
        backup=RssFeedsSource(client),
    )
    return build_parser(
        source=source,
        fetcher=GoogleNewsArticleFetcher(client),
        clock=SystemClock(),
        settings=settings,
    )

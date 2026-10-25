from collections.abc import Iterator
from concurrent.futures import Executor, Future
from datetime import UTC, date, datetime, timedelta
from urllib.parse import quote

from apps.news.application.ports import FetchedArticle, SourceError
from apps.news.domain.articles import RawArticle

NOW = datetime(2026, 10, 21, 12, 0, tzinfo=UTC)


class FakeClock:
    def __init__(self, now: datetime = NOW) -> None:
        self.current = now

    def now(self) -> datetime:
        return self.current

    def advance(self, **delta: float) -> None:
        self.current += timedelta(**delta)


def raw_article(
    title: str,
    *,
    days_ago: float = 1,
    source: str = "Интерфакс",
    domain: str = "interfax.ru",
    link: str | None = None,
    published_at: datetime | None = None,
    summary: str = "",
) -> RawArticle:
    return RawArticle(
        source_link=link or f"https://news.example/{quote(title)}",
        title=title,
        source_name=source,
        source_domain=domain,
        published_at=published_at or NOW - timedelta(days=days_ago),
        summary=summary,
    )


class FakeNewsSource:
    """Отдаёт заранее заданные статьи по запросу одной страницей и запоминает,
    о чём его спрашивали."""

    def __init__(self) -> None:
        self.articles: dict[str, list[RawArticle]] = {}
        self.failing_queries: set[str] = set()
        self.calls: list[tuple[str, date, date]] = []

    def pages(self, query: str, date_from: date, date_to: date) -> Iterator[list[RawArticle]]:
        self.calls.append((query, date_from, date_to))
        if query in self.failing_queries:
            raise SourceError(f"источник недоступен для «{query}»")
        yield list(self.articles.get(query, []))


class FakeFetcher:
    def __init__(self) -> None:
        self.pages: dict[str, FetchedArticle | Exception] = {}
        self.calls: list[str] = []

    def fetch(self, source_link: str) -> FetchedArticle:
        self.calls.append(source_link)
        page = self.pages.get(source_link, FetchedArticle(url=source_link, text=None))
        if isinstance(page, Exception):
            raise page
        return page


class StalledExecutor(Executor):
    """Принимает задачи, но не выполняет: так выглядит обновление, не успевшее к ответу."""

    def __init__(self) -> None:
        self.tasks = []

    def submit(self, fn, /, *args, **kwargs) -> Future:
        self.tasks.append((fn, args, kwargs))
        return Future()

    def run_all(self) -> None:
        for fn, args, kwargs in self.tasks:
            fn(*args, **kwargs)


class CrashingSource:
    """Источник, который падает не так, как положено источнику: не SourceError."""

    def pages(self, query: str, date_from: date, date_to: date) -> Iterator[list[RawArticle]]:
        raise RuntimeError("парсер ленты упал")


class InlineExecutor(Executor):
    """Выполняет задачу сразу в вызывающем потоке, чтобы тесты шли в одной транзакции."""

    def submit(self, fn, /, *args, **kwargs) -> Future:
        future = Future()
        try:
            future.set_result(fn(*args, **kwargs))
        except Exception as error:
            future.set_exception(error)
        return future

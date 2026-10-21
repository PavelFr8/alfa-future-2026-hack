"""Поиск новостей через RSS Google News: ключевые слова и диапазон дат."""

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from urllib.parse import urlsplit

import feedparser
import httpx

from ..application.ports import SourceError
from ..domain.articles import RawArticle, clean_title

SEARCH_URL = "https://news.google.com/rss/search"
# Google отдаёт не больше 100 статей на запрос, поэтому длинный период режем на окна.
DEFAULT_WINDOW_DAYS = 10
# Сколько запросов к Google может идти одновременно по всем темам процесса. Больше — и он
# начинает отвечать 429.
MAX_PARALLEL_REQUESTS = 4


class GoogleNewsSource:
    def __init__(
        self,
        client: httpx.Client,
        window_days: int = DEFAULT_WINDOW_DAYS,
        max_parallel_requests: int = MAX_PARALLEL_REQUESTS,
    ) -> None:
        self._client = client
        self._window_days = window_days
        self._request_slots = threading.BoundedSemaphore(max_parallel_requests)

    def search(self, query: str, date_from: date, date_to: date) -> list[RawArticle]:
        windows = split_windows(date_from, date_to, self._window_days)
        with ThreadPoolExecutor(max_workers=len(windows) or 1) as pool:
            futures = [pool.submit(self._search_window, query, *window) for window in windows]

        articles, errors = [], []
        for future in futures:
            try:
                articles.extend(future.result())
            except httpx.HTTPError as error:
                errors.append(error)
        if errors and not articles:
            raise SourceError(f"Google News не ответил на «{query}»: {errors[0]}")
        return articles

    def _search_window(self, query: str, start: date, end: date) -> list[RawArticle]:
        params = {"q": build_query(query, start, end), "hl": "ru", "gl": "RU", "ceid": "RU:ru"}
        with self._request_slots:
            response = self._client.get(SEARCH_URL, params=params)
        response.raise_for_status()
        return parse_feed(response.content)


def split_windows(date_from: date, date_to: date, window_days: int) -> list[tuple[date, date]]:
    windows = []
    start = date_from
    while start <= date_to:
        end = min(start + timedelta(days=window_days - 1), date_to)
        windows.append((start, end))
        start = end + timedelta(days=1)
    return windows


def build_query(query: str, start: date, end: date) -> str:
    # before: в Google News не включает саму дату, поэтому берём следующий день.
    return f"{query} after:{start.isoformat()} before:{(end + timedelta(days=1)).isoformat()}"


def parse_feed(content: bytes) -> list[RawArticle]:
    articles = []
    for entry in feedparser.parse(content).entries:
        published = entry.get("published_parsed")
        if not entry.get("link") or not entry.get("title") or not published:
            continue
        # Ссылку потом откроют агент и фронт, поэтому javascript: и подобное отбрасываем.
        if urlsplit(entry.link).scheme not in ("http", "https"):
            continue
        source = entry.get("source") or {}
        source_name = (source.get("title") or "").strip()
        articles.append(
            RawArticle(
                source_link=entry.link,
                title=clean_title(entry.title, source_name),
                source_name=source_name,
                source_domain=_domain(source.get("href") or ""),
                published_at=datetime(*published[:6], tzinfo=UTC),
            )
        )
    return articles


def _domain(url: str) -> str:
    return (urlsplit(url).hostname or "").removeprefix("www.")

"""Ленты крупных российских изданий — запасной источник новостей.

Ленты хранят от нескольких часов до пары суток, поэтому месяц назад не достают. Нужны на
случай, когда Яндекс Новости недоступны или показывают капчу.
"""

import logging
import re
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from urllib.parse import urlsplit

import feedparser
import httpx

from ..application.ports import SourceError
from ..domain.articles import RawArticle
from ..domain.dedup import title_tokens

logger = logging.getLogger(__name__)

FEEDS = {
    "Интерфакс": "https://www.interfax.ru/rss.asp",
    "ТАСС": "https://tass.ru/rss/v2.xml",
    "РБК": "https://rssexport.rbc.ru/rbcnews/news/30/full.rss",
    "Коммерсантъ": "https://www.kommersant.ru/RSS/news.xml",
    "Ведомости": "https://www.vedomosti.ru/rss/news",
    "РИА Новости": "https://ria.ru/export/rss2/archive/index.xml",
    "Лента.ру": "https://lenta.ru/rss",
    "Банк России": "https://www.cbr.ru/rss/eventrss",
    "Банки.ру": "https://www.banki.ru/xml/news.rss",
}
# Ленты общие для всех запросов, поэтому скачиваем их не чаще раза в пять минут.
FEEDS_TTL_SECONDS = 300
# Если не ответила ни одна лента, минуту не пробуем снова, чтобы поиск не ждал таймауты.
FEEDS_RETRY_SECONDS = 60
HTML_TAG = re.compile(r"<[^>]+>")
SPACE_BEFORE_PUNCTUATION = re.compile(r"\s+([.,;:!?])")


class RssFeedsSource:
    def __init__(
        self,
        client: httpx.Client,
        feeds: dict[str, str] = FEEDS,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._client = client
        self._feeds = feeds
        self._monotonic = monotonic
        self._lock = threading.Lock()
        self._items: list[tuple[RawArticle, frozenset[str]]] = []
        self._loaded_at: float | None = None
        self._failed_at: float | None = None

    def pages(self, query: str, date_from: date, date_to: date) -> Iterator[list[RawArticle]]:
        # Ленты не листаются: всё, что в них нашлось, — одна страница.
        yield self.search(query, date_from, date_to)

    def search(self, query: str, date_from: date, date_to: date) -> list[RawArticle]:
        wanted = title_tokens(query)
        return [
            article
            for article, words in self._recent_items()
            if date_from <= article.published_at.date() <= date_to and _covers(wanted, words)
        ]

    def _recent_items(self) -> list[tuple[RawArticle, frozenset[str]]]:
        with self._lock:
            now = self._monotonic()
            if self._failed_at is not None and now - self._failed_at < FEEDS_RETRY_SECONDS:
                raise SourceError("Ленты изданий недавно не ответили, пробую позже")
            if self._loaded_at is None or now - self._loaded_at > FEEDS_TTL_SECONDS:
                try:
                    self._items = self._download_all()
                except SourceError:
                    self._failed_at = now
                    raise
                self._loaded_at, self._failed_at = now, None
            return self._items

    def _download_all(self) -> list[tuple[RawArticle, frozenset[str]]]:
        with ThreadPoolExecutor(max_workers=len(self._feeds)) as pool:
            futures = {name: pool.submit(self._download, url) for name, url in self._feeds.items()}

        items, failures = [], 0
        for name, future in futures.items():
            try:
                items += parse_feed(future.result(), name)
            except httpx.HTTPError as error:
                failures += 1
                logger.warning("Лента %s недоступна: %s", name, error)
        if failures == len(self._feeds):
            raise SourceError("Ни одна лента изданий не ответила")
        return items

    def _download(self, url: str) -> bytes:
        response = self._client.get(url, follow_redirects=True)
        response.raise_for_status()
        return response.content


def parse_feed(content: bytes, source_name: str) -> list[tuple[RawArticle, frozenset[str]]]:
    items = []
    for entry in feedparser.parse(content).entries:
        published = entry.get("published_parsed") or entry.get("updated_parsed")
        if not entry.get("link") or not entry.get("title") or not published:
            continue
        # Ссылку потом откроют агент и фронт, поэтому javascript: и подобное отбрасываем.
        if urlsplit(entry.link).scheme not in ("http", "https"):
            continue
        summary = plain_text(entry.get("summary", ""))
        article = RawArticle(
            source_link=entry.link,
            title=entry.title.strip(),
            source_name=source_name,
            source_domain=(urlsplit(entry.link).hostname or "").removeprefix("www."),
            published_at=datetime(*published[:6], tzinfo=UTC),
            summary=summary,
        )
        items.append((article, title_tokens(f"{entry.title} {summary}")))
    return items


def plain_text(html: str) -> str:
    text = " ".join(HTML_TAG.sub(" ", html).split())
    return SPACE_BEFORE_PUNCTUATION.sub(r"\1", text)


def _covers(wanted: frozenset[str], words: frozenset[str]) -> bool:
    # Короткий запрос должен совпасть целиком, длинный — хотя бы наполовину.
    needed = len(wanted) if len(wanted) <= 2 else (len(wanted) + 1) // 2
    return bool(wanted) and len(wanted & words) >= needed

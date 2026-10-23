"""Что сценариям парсера нужно от внешнего мира. Реализации — в infrastructure, фейки — в тестах."""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime
from typing import Protocol

from ..domain.articles import RawArticle


class SourceError(Exception):
    """Новостной источник не ответил или ответил ошибкой."""


class FetchError(Exception):
    """Не удалось получить оригинальную статью."""


@dataclass(frozen=True)
class FetchedArticle:
    url: str
    text: str | None


class NewsSource(Protocol):
    def pages(self, query: str, date_from: date, date_to: date) -> Iterator[list[RawArticle]]:
        """Выдача по запросу, страница за страницей, от свежих заметок к старым."""
        ...


class ArticleFetcher(Protocol):
    def fetch(self, source_link: str) -> FetchedArticle: ...


class Clock(Protocol):
    """Часы подменяются в тестах, чтобы проверять свежесть кэша без ожидания."""

    def now(self) -> datetime: ...

import logging
import time
from collections.abc import Callable, Iterator
from datetime import date

from ..domain.articles import RawArticle
from .ports import NewsSource, SourceError

logger = logging.getLogger(__name__)

# Недоступный источник отвечает таймаутом, поэтому после отказа какое-то время его не трогаем.
PRIMARY_COOLDOWN_SECONDS = 600


class FallbackSource:
    """Ищет в основном источнике, а если он недоступен — в запасном."""

    def __init__(
        self,
        primary: NewsSource,
        backup: NewsSource,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._primary = primary
        self._backup = backup
        self._monotonic = monotonic
        self._primary_down_until = 0.0

    @property
    def using_backup(self) -> bool:
        return self._monotonic() < self._primary_down_until

    def pages(self, query: str, date_from: date, date_to: date) -> Iterator[list[RawArticle]]:
        if self._monotonic() >= self._primary_down_until:
            try:
                # Недоступность видна по первой странице; сбой на следующих основной источник
                # переживает сам и просто отдаёт меньше страниц.
                pages = self._primary.pages(query, date_from, date_to)
                first = next(pages, [])
            except SourceError as error:
                self._primary_down_until = self._monotonic() + PRIMARY_COOLDOWN_SECONDS
                logger.warning("Основной источник недоступен, переключаюсь на запасной: %s", error)
            else:
                yield first
                yield from pages
                return
        yield from self._backup.pages(query, date_from, date_to)

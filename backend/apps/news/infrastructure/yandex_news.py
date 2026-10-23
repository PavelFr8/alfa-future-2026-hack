"""Поиск через Яндекс Новости — агрегатор российских изданий, доступный без VPN."""

import heapq
import itertools
import logging
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, time, timedelta
from time import sleep
from urllib.parse import urlsplit

import httpx

from ..application.ports import SourceError
from ..domain.articles import RawArticle, strip_tracking_params

logger = logging.getLogger(__name__)

SEARCH_URL = "https://dzen.ru/news/search"
# Больше 10 страниц по 20 заметок Яндекс не отдаёт. По редкой теме это весь месяц,
# по частой (Сбербанк, нефть) — последние одна-две недели.
MAX_PAGES = 10
# Яндекс быстро показывает капчу на частые запросы, поэтому одновременно идём не больше двух.
MAX_PARALLEL_REQUESTS = 2
# Новому клиенту выдача приходит с третьего раза (см. _load_page), четвёртая попытка — запас.
ATTEMPTS = 4
EMPTY_PAGE_PAUSE_SECONDS = 1.0


class FirstPagesFirst:
    """Пускает к Яндексу не больше slots запросов сразу, а из ждущих первым — запрос
    с самой ранней страницей выдачи.

    Когда холодных тем много, все они сначала получают свежие новости, а глубину месяца
    догружают следом. Поэтому к сроку ответа ни одна тема не остаётся пустой.
    """

    def __init__(self, slots: int) -> None:
        self._free = slots
        self._queue: list[tuple[int, int]] = []
        self._tickets = itertools.count()
        self._changed = threading.Condition()

    @contextmanager
    def slot(self, page: int) -> Iterator[None]:
        with self._changed:
            ticket = (page, next(self._tickets))
            heapq.heappush(self._queue, ticket)
            self._changed.wait_for(lambda: self._free > 0 and self._queue[0] == ticket)
            heapq.heappop(self._queue)
            self._free -= 1
            # Свободный слот мог остаться — пусть его займёт следующий в очереди.
            self._changed.notify_all()
        try:
            yield
        finally:
            with self._changed:
                self._free += 1
                self._changed.notify_all()


class YandexNewsSource:
    def __init__(
        self,
        client: httpx.Client,
        max_pages: int = MAX_PAGES,
        max_parallel_requests: int = MAX_PARALLEL_REQUESTS,
        sleep: Callable[[float], None] = sleep,
    ) -> None:
        self._client = client
        self._max_pages = max_pages
        self._requests = FirstPagesFirst(max_parallel_requests)
        self._sleep = sleep

    def pages(self, query: str, date_from: date, date_to: date) -> Iterator[list[RawArticle]]:
        """Листает выдачу от новых заметок к старым, пока не дойдёт до date_from, и отдаёт
        её по странице: свежие заметки можно сохранить, не дожидаясь старых.

        Фильтр по датам Яндекс принимает, но выдачу им не ограничивает, поэтому период
        отсекаем сами.
        """
        period_start = datetime.combine(date_from, time.min, tzinfo=UTC)
        period_end = datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=UTC)
        for page in range(self._max_pages):
            try:
                articles, has_next_page = self._fetch_page(query, page)
                if page == 0 and not articles:
                    # Под нагрузкой Яндекс изредка отдаёт пустую выдачу вместо капчи. Без повтора
                    # тема на час закэшировалась бы пустой, а ошибка увела бы все темы на ленты.
                    self._sleep(EMPTY_PAGE_PAUSE_SECONDS)
                    articles, has_next_page = self._fetch_page(query, page)
            except SourceError as error:
                if page == 0:
                    raise
                # Свежие страницы уже отданы, а они важнее старых. Сбой сети здесь штатный,
                # поэтому без трассировки.
                logger.warning(
                    "Яндекс Новости оборвали выдачу по «%s» на странице %d: %s", query, page, error
                )
                return
            yield [a for a in articles if period_start <= a.published_at < period_end]
            # В сюжете рядом со свежими заметками бывают старые, поэтому останавливаемся,
            # только когда старше начала периода вся страница.
            whole_page_is_older = all(article.published_at < period_start for article in articles)
            if whole_page_is_older or not has_next_page:
                return

    def _fetch_page(self, query: str, page: int) -> tuple[list[RawArticle], bool]:
        data = self._load_page(query, page)
        try:
            articles = parse_stories(data.get("stories") or [])
        except (AttributeError, TypeError, ValueError, OverflowError, OSError) as error:
            # Формат выдачи нигде не описан и может поменяться; тогда переключимся на ленты.
            # OSError — так fromtimestamp на Windows сообщает о невозможной дате.
            raise SourceError(f"Яндекс Новости поменяли формат выдачи: {error!r}") from error
        return articles, bool(data.get("nextPage"))

    def _load_page(self, query: str, page: int) -> dict:
        params = {"text": query, "sortby": "date", "ajax": 1, "p": page}
        # Клиента без cookie Дзен по очереди отправляет проверять вход в Яндексе и в VK.
        # Каждый такой редирект сам ставит cookie «уже проверили», поэтому по нему не идём,
        # а просто спрашиваем ещё раз. Капча тоже приходит редиректом и после попыток
        # превращается в ошибку.
        for _ in range(ATTEMPTS):
            with self._requests.slot(page):
                try:
                    response = self._client.get(SEARCH_URL, params=params)
                except httpx.HTTPError as error:
                    raise SourceError(f"Яндекс Новости не ответили: {error}") from error
            if response.is_redirect:
                continue
            if response.status_code != 200:
                raise SourceError(f"Яндекс Новости ответили {response.status_code}")
            try:
                payload = response.json()
            except ValueError:
                continue  # HTML вместо JSON: страница входа или капча
            if not isinstance(payload, dict) or not isinstance(payload.get("data"), dict):
                raise SourceError("Яндекс Новости поменяли формат выдачи")
            return payload["data"]
        raise SourceError("Яндекс Новости не отдали выдачу: похоже на капчу или страницу входа")


def parse_stories(stories: list[dict]) -> list[RawArticle]:
    """Сюжет Яндекса — несколько заметок разных изданий; берём каждую."""
    articles = []
    for story in stories:
        for note in story.get("docs") or []:
            link = note.get("url") or ""
            published = (note.get("studioDocumentStats") or {}).get("docPubDate")
            title = _joined(note.get("title"))
            if not link or not published or not title:
                continue
            if urlsplit(link).scheme not in ("http", "https"):
                continue
            articles.append(
                RawArticle(
                    source_link=strip_tracking_params(link),
                    title=title,
                    source_name=(note.get("sourceName") or "").strip(),
                    source_domain=(urlsplit(link).hostname or "").removeprefix("www."),
                    published_at=datetime.fromtimestamp(published, UTC),
                    summary=_joined(note.get("text")),
                )
            )
    return articles


def _joined(parts: list[dict] | None) -> str:
    # Заголовки и анонсы приходят кусками: Яндекс выделяет в них слова запроса.
    text = "".join(part.get("text", "") for part in parts or [])
    return " ".join(text.replace("\xa0", " ").split())

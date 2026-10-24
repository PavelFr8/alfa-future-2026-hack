from collections.abc import Iterator
from datetime import date
from pathlib import Path

import httpx
import pytest

from apps.news.application.fallback import FallbackSource
from apps.news.application.ports import SourceError
from apps.news.infrastructure.rss_feeds import RssFeedsSource

from .fakes import FakeNewsSource, raw_article

FEED = (Path(__file__).parent / "fixtures" / "rss_feed_sample.xml").read_bytes()
MONTH = (date(2026, 9, 21), date(2026, 10, 21))


def feeds_source(handler, feeds=None, monotonic=lambda: 0.0) -> RssFeedsSource:
    return RssFeedsSource(
        httpx.Client(transport=httpx.MockTransport(handler)),
        feeds=feeds or {"Интерфакс": "https://feeds.example/interfax"},
        monotonic=monotonic,
    )


def serve_feed(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, content=FEED)


def one_item_feed(title: str, link: str = "https://www.interfax.ru/business/1") -> bytes:
    return (
        '<rss version="2.0"><channel><item>'
        f"<title>{title}</title><link>{link}</link>"
        "<pubDate>Wed, 21 Oct 2026 09:00:00 +0300</pubDate>"
        "</item></channel></rss>"
    ).encode()


def found(source, query: str) -> list:
    """Вся выдача источника по запросу, без деления на страницы."""
    return [article for page in source.pages(query, *MONTH) for article in page]


def finds(query: str, title: str) -> bool:
    source = feeds_source(lambda request: httpx.Response(200, content=one_item_feed(title)))
    return bool(source.search(query, *MONTH))


def test_feed_items_are_filtered_by_query_words():
    articles = feeds_source(serve_feed).search("ключевая ставка ЦБ", *MONTH)

    assert [article.title for article in articles] == ["ЦБ сохранил ключевую ставку на уровне 14%"]
    assert articles[0].source_name == "Интерфакс"
    assert articles[0].source_domain == "interfax.ru"
    assert articles[0].source_link == "https://www.interfax.ru/business/1001"


def test_long_query_needs_only_half_of_its_words():
    articles = feeds_source(serve_feed).search("Китай импорт экспорт Россия", *MONTH)

    assert [article.title for article in articles] == ["Экспорт пшеницы в Китай вырос на 20%"]


def test_feed_search_respects_dates():
    source = feeds_source(serve_feed)

    assert source.search("Китай экспорт", date(2026, 10, 21), date(2026, 10, 21)) == []


def test_feeds_are_downloaded_once_for_many_queries_and_again_after_five_minutes():
    requests = []
    clock = {"now": 0.0}

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return serve_feed(request)

    source = feeds_source(handler, monotonic=lambda: clock["now"])
    source.search("ключевая ставка", *MONTH)
    source.search("экспорт Китай", *MONTH)
    assert len(requests) == 1

    clock["now"] = 301
    source.search("ключевая ставка", *MONTH)
    assert len(requests) == 2


def test_one_broken_feed_does_not_hide_the_others():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "broken.example":
            return httpx.Response(503)
        return serve_feed(request)

    source = feeds_source(
        handler,
        feeds={
            "Интерфакс": "https://feeds.example/interfax",
            "Лежит": "https://broken.example/rss",
        },
    )

    assert len(source.search("ключевая ставка", *MONTH)) == 1


def test_all_feeds_down_is_a_source_error():
    source = feeds_source(lambda request: httpx.Response(503))

    with pytest.raises(SourceError):
        source.search("ключевая ставка", *MONTH)


class UnreachableSource:
    def __init__(self) -> None:
        self.calls = 0

    def pages(self, query: str, date_from: date, date_to: date) -> Iterator[list]:
        self.calls += 1
        raise SourceError("Яндекс Новости не ответили")


def test_fallback_prefers_primary_source_when_it_works():
    primary, backup = FakeNewsSource(), FakeNewsSource()
    primary.articles["ставка"] = [raw_article("Новость из Яндекс Новостей")]

    articles = found(FallbackSource(primary, backup), "ставка")

    assert [article.title for article in articles] == ["Новость из Яндекс Новостей"]
    assert backup.calls == []


def test_fallback_uses_backup_when_primary_is_down():
    backup = FakeNewsSource()
    backup.articles["ставка"] = [raw_article("Новость из ленты Интерфакса")]

    articles = found(FallbackSource(UnreachableSource(), backup), "ставка")

    assert [article.title for article in articles] == ["Новость из ленты Интерфакса"]


def test_fallback_gives_primary_ten_minutes_to_recover():
    clock = {"now": 0.0}
    primary = UnreachableSource()
    source = FallbackSource(primary, FakeNewsSource(), monotonic=lambda: clock["now"])

    found(source, "ставка")
    clock["now"] = 300
    found(source, "ставка")
    assert primary.calls == 1

    clock["now"] = 601
    found(source, "ставка")
    assert primary.calls == 2


@pytest.mark.parametrize(
    ("query", "text", "expected"),
    [
        ("ключевая ставка ЦБ", "ЦБ сохранил ключевую ставку", True),
        ("Китай импорт экспорт", "Экспорт пшеницы в Китай вырос", True),
        ("оптовая торговля продуктами", "Оптовые продажи продуктов выросли", True),
        ("оптовая торговля продуктами", "Рост розничных продаж в США", False),
        ("оптовая торговля продуктами", "Торговые индексы продолжают расти", False),
    ],
)
def test_query_matching_ignores_word_endings_but_not_other_words(query, text, expected):
    assert finds(query, text) is expected


def test_feed_entries_with_non_web_links_are_skipped():
    feed = one_item_feed("Ключевая ставка сохранена", link="javascript:alert(1)")
    source = feeds_source(lambda request: httpx.Response(200, content=feed))

    assert source.search("ключевая ставка", *MONTH) == []


def test_unavailable_feeds_are_not_retried_on_every_search():
    requests = []
    clock = {"now": 0.0}

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(503)

    source = feeds_source(handler, monotonic=lambda: clock["now"])
    for _ in range(2):
        with pytest.raises(SourceError):
            source.search("ключевая ставка", *MONTH)
    assert len(requests) == 1

    clock["now"] = 61
    with pytest.raises(SourceError):
        source.search("ключевая ставка", *MONTH)
    assert len(requests) == 2


def test_feed_description_becomes_article_summary():
    [article] = feeds_source(serve_feed).search("Китай экспорт", *MONTH)

    assert article.summary == "Поставки зерна выросли за девять месяцев."


def test_fallback_reports_when_it_works_on_backup():
    clock = {"now": 0.0}
    source = FallbackSource(UnreachableSource(), FakeNewsSource(), monotonic=lambda: clock["now"])
    assert source.using_backup is False

    found(source, "ставка")
    assert source.using_backup is True

    clock["now"] = 601
    assert source.using_backup is False

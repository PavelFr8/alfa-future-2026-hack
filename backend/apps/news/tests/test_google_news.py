import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from pathlib import Path

import httpx
import pytest

from apps.news.application.ports import SourceError
from apps.news.infrastructure.google_news import (
    GoogleNewsSource,
    build_query,
    parse_feed,
    split_windows,
)

SAMPLE_FEED = (Path(__file__).parent / "fixtures" / "google_news_sample.xml").read_bytes()
MONTH = (date(2026, 9, 21), date(2026, 10, 20))


def test_parse_feed_reads_title_source_and_date():
    articles = parse_feed(SAMPLE_FEED)

    assert len(articles) == 4
    first = articles[0]
    assert first.title == "ЦБ сохранил ключевую ставку 14%"
    assert first.source_name == "Интерфакс"
    assert first.source_domain == "interfax.ru"
    assert first.source_link == "https://news.google.com/rss/articles/CBMiSampleAAA?oc=5"
    assert first.published_at == datetime(2026, 10, 19, 7, 0, tzinfo=UTC)


def test_parse_feed_keeps_articles_without_source_and_skips_ones_without_date():
    titles = [article.title for article in parse_feed(SAMPLE_FEED)]

    assert "Заметка без источника" in titles
    assert all("без даты" not in title for title in titles)


def test_split_windows_covers_period_without_gaps():
    windows = split_windows(date(2026, 9, 21), date(2026, 10, 20), window_days=10)

    assert windows == [
        (date(2026, 9, 21), date(2026, 9, 30)),
        (date(2026, 10, 1), date(2026, 10, 10)),
        (date(2026, 10, 11), date(2026, 10, 20)),
    ]
    assert split_windows(date(2026, 10, 20), date(2026, 10, 20), 10) == [
        (date(2026, 10, 20), date(2026, 10, 20))
    ]
    assert split_windows(date(2026, 10, 21), date(2026, 10, 20), 10) == []


def test_build_query_adds_inclusive_date_range():
    query = build_query("ключевая ставка", date(2026, 10, 1), date(2026, 10, 10))

    assert query == "ключевая ставка after:2026-10-01 before:2026-10-11"


def test_search_requests_every_window_in_russian():
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, content=SAMPLE_FEED)

    source = GoogleNewsSource(httpx.Client(transport=httpx.MockTransport(handler)), window_days=10)

    articles = source.search("ключевая ставка", date(2026, 9, 21), date(2026, 10, 20))

    assert len(requests) == 3
    assert len(articles) == 12
    params = requests[0].url.params
    assert (params["hl"], params["gl"], params["ceid"]) == ("ru", "RU", "RU:ru")
    assert params["q"].startswith("ключевая ставка after:")


def test_search_returns_what_it_got_when_some_windows_fail():
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if "after:2026-10-01" in request.url.params["q"]:
            return httpx.Response(503)
        return httpx.Response(200, content=SAMPLE_FEED)

    source = GoogleNewsSource(httpx.Client(transport=httpx.MockTransport(handler)), window_days=10)

    articles = source.search("ставка", date(2026, 9, 21), date(2026, 10, 20))

    assert calls["count"] == 3
    assert len(articles) == 8


def test_search_raises_when_source_is_down():
    source = GoogleNewsSource(
        httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(503)))
    )

    with pytest.raises(SourceError):
        source.search("ставка", date(2026, 10, 1), date(2026, 10, 20))


def test_parse_feed_skips_links_that_are_not_web_pages():
    feed = SAMPLE_FEED.replace(
        b"https://news.google.com/rss/articles/CBMiSampleAAA?oc=5", b"javascript:alert(1)"
    )

    titles = [article.title for article in parse_feed(feed)]

    assert "ЦБ сохранил ключевую ставку 14%" not in titles


def test_parallel_requests_to_google_are_limited_across_searches():
    lock = threading.Lock()
    load = {"current": 0, "max": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        with lock:
            load["current"] += 1
            load["max"] = max(load["max"], load["current"])
        time.sleep(0.05)
        with lock:
            load["current"] -= 1
        return httpx.Response(200, content=SAMPLE_FEED)

    source = GoogleNewsSource(
        httpx.Client(transport=httpx.MockTransport(handler)), max_parallel_requests=2
    )
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(lambda query: source.search(query, *MONTH), ["ставка", "курс", "инфляция"]))

    assert load["max"] == 2

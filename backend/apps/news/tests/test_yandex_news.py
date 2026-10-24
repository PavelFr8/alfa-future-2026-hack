import threading
import time
from datetime import UTC, date, datetime

import httpx
import pytest

from apps.news.application.ports import SourceError
from apps.news.infrastructure.yandex_news import FirstPagesFirst, YandexNewsSource, parse_stories

MONTH = (date(2026, 9, 21), date(2026, 10, 21))


def timestamp(*moment: int) -> int:
    return int(datetime(*moment, tzinfo=UTC).timestamp())


def doc(title: str, url: str, published: tuple, source: str = "Интерфакс") -> dict:
    """Заметка в том виде, в каком её отдаёт выдача Яндекс Новостей."""
    return {
        "sourceName": source,
        "title": [{"isSearched": False, "text": title}],
        "text": [{"isSearched": False, "text": ""}],
        "url": url,
        "studioDocumentStats": {"docPubDate": timestamp(*published)},
    }


def page(*docs: dict, has_next: bool = True) -> dict:
    next_page = "/news/search?ajax=1&p=1" if has_next else None
    return {"data": {"stories": [{"docs": list(docs)}], "nextPage": next_page}}


def source_answering(pages: list[dict], requests: list | None = None) -> YandexNewsSource:
    def handler(request: httpx.Request) -> httpx.Response:
        if requests is not None:
            requests.append(request)
        return httpx.Response(200, json=pages[int(request.url.params["p"])])

    return YandexNewsSource(httpx.Client(transport=httpx.MockTransport(handler)))


def found(source: YandexNewsSource, query: str) -> list:
    """Вся выдача по запросу за месяц, без деления на страницы."""
    return [article for page in source.pages(query, *MONTH) for article in page]


def test_parse_stories_reads_every_note_of_every_story():
    first_note = {
        "sourceName": "Интерфакс",
        "title": [
            {"isSearched": False, "text": "ЦБ сохранил "},
            {"isSearched": True, "text": "ключевую\xa0ставку"},
        ],
        "text": [{"isSearched": False, "text": "Совет директоров сохранил ставку 14%."}],
        "url": "https://www.interfax.ru/business/1?utm_source=yxnews&utm_medium=desktop",
        "studioDocumentStats": {"docPubDate": timestamp(2026, 10, 21, 9, 0)},
    }
    second_note = doc(
        "Банк России не стал менять ставку", "https://www.rbc.ru/2", (2026, 10, 21, 10), "РБК"
    )

    articles = parse_stories([{"docs": [first_note, second_note]}])

    first = articles[0]
    assert first.title == "ЦБ сохранил ключевую ставку"
    assert first.summary == "Совет директоров сохранил ставку 14%."
    assert first.source_link == "https://www.interfax.ru/business/1"
    assert first.source_domain == "interfax.ru"
    assert first.published_at == datetime(2026, 10, 21, 9, 0, tzinfo=UTC)
    assert [article.source_name for article in articles] == ["Интерфакс", "РБК"]


def test_parse_stories_skips_notes_without_link_date_or_web_address():
    no_date = {**doc("Без даты", "https://site.ru/1", (2026, 10, 21, 9)), "studioDocumentStats": {}}
    stories = [
        {
            "docs": [
                doc("Без ссылки", "", (2026, 10, 21, 9)),
                no_date,
                doc("Опасная ссылка", "javascript:alert(1)", (2026, 10, 21, 9)),
                doc("Нормальная", "https://site.ru/2", (2026, 10, 21, 9)),
            ]
        }
    ]

    assert [article.title for article in parse_stories(stories)] == ["Нормальная"]


def test_search_pages_back_until_a_whole_page_is_older_than_the_period():
    requests = []
    pages = [
        page(
            doc("Уже завтра", "https://site.ru/0", (2026, 10, 22, 9)),
            doc("Сегодня", "https://site.ru/1", (2026, 10, 21, 9)),
        ),
        # Старая заметка внутри свежего сюжета не должна останавливать листание.
        page(
            doc("Две недели назад", "https://site.ru/2", (2026, 10, 7, 9)),
            doc("Начало длинного сюжета", "https://site.ru/3", (2026, 8, 1, 9)),
        ),
        page(
            doc("Ещё в окне", "https://site.ru/4", (2026, 9, 22, 9)),
            doc("Уже до окна", "https://site.ru/5", (2026, 9, 20, 9)),
        ),
        page(doc("Вся страница до окна", "https://site.ru/6", (2026, 9, 10, 9))),
        page(doc("Эту страницу не запрашиваем", "https://site.ru/7", (2026, 9, 1, 9))),
    ]

    articles = found(source_answering(pages, requests), "ключевая ставка")

    assert [article.title for article in articles] == ["Сегодня", "Две недели назад", "Ещё в окне"]
    assert len(requests) == 4
    params = requests[0].url.params
    assert (params["text"], params["sortby"], params["ajax"]) == ("ключевая ставка", "date", "1")


def test_each_page_is_given_out_before_the_next_one_is_requested():
    requests = []
    pages = [
        page(doc("Сегодня", "https://site.ru/1", (2026, 10, 21, 9))),
        page(doc("Вчера", "https://site.ru/2", (2026, 10, 20, 9)), has_next=False),
    ]

    first = next(source_answering(pages, requests).pages("ставка", *MONTH))

    assert [article.title for article in first] == ["Сегодня"]
    assert len(requests) == 1


def test_waiting_requests_for_first_pages_go_before_deeper_ones():
    gate = FirstPagesFirst(slots=1)
    order = []

    def ask(page_number: int) -> None:
        with gate.slot(page_number):
            order.append(page_number)

    with gate.slot(0):
        waiting = [threading.Thread(target=ask, args=(number,)) for number in (3, 0, 1)]
        for thread in waiting:
            thread.start()
        while len(gate._queue) < len(waiting):  # пока слот занят, все встают в очередь
            time.sleep(0.01)
    for thread in waiting:
        thread.join(timeout=5)

    assert order == [0, 1, 3]


def test_failure_on_a_later_page_keeps_what_was_found():
    first_page = page(doc("Свежая", "https://site.ru/1", (2026, 10, 21, 9)))

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params["p"] == "0":
            return httpx.Response(200, json=first_page)
        return httpx.Response(503)

    source = YandexNewsSource(httpx.Client(transport=httpx.MockTransport(handler)))

    assert [article.title for article in found(source, "ставка")] == ["Свежая"]


EMPTY_PAGE = {"data": {"stories": [], "nextPage": None}}


def test_empty_first_page_is_asked_again_before_it_is_trusted():
    # Под нагрузкой Яндекс изредка отдаёт пустую выдачу вместо капчи.
    answers = [
        EMPTY_PAGE,
        page(doc("Курс рубля", "https://site.ru/1", (2026, 10, 21, 9)), has_next=False),
    ]
    pauses = []

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=answers.pop(0))

    source = YandexNewsSource(
        httpx.Client(transport=httpx.MockTransport(handler)), sleep=pauses.append
    )

    assert [article.title for article in found(source, "курс рубля")] == ["Курс рубля"]
    assert len(pauses) == 1


def test_query_without_news_stays_empty_and_is_not_an_error():
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=EMPTY_PAGE)

    source = YandexNewsSource(
        httpx.Client(transport=httpx.MockTransport(handler)), sleep=lambda _: None
    )

    assert found(source, "редкая тема") == []
    assert len(requests) == 2


def test_search_stops_when_there_are_no_more_pages():
    requests = []
    pages = [page(doc("Единственная", "https://site.ru/1", (2026, 10, 21, 9)), has_next=False)]

    articles = found(source_answering(pages, requests), "ставка")

    assert len(articles) == 1
    assert len(requests) == 1


def test_search_gets_past_login_checks_by_asking_again():
    answers = [
        httpx.Response(302, headers={"location": "https://sso.passport.yandex.ru/push"}),
        httpx.Response(302, headers={"location": "https://login.vk.com/?act=autologin"}),
        httpx.Response(
            200, json=page(doc("После SSO", "https://site.ru/1", (2026, 10, 21, 9)), has_next=False)
        ),
    ]
    requested_hosts = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested_hosts.append(request.url.host)
        return answers.pop(0)

    source = YandexNewsSource(httpx.Client(transport=httpx.MockTransport(handler)))

    assert [article.title for article in found(source, "ставка")] == ["После SSO"]
    assert requested_hosts == ["dzen.ru"] * 3


@pytest.mark.parametrize(
    "captcha",
    [
        httpx.Response(302, headers={"location": "https://dzen.ru/showcaptcha?retpath=..."}),
        httpx.Response(200, text="<html><form action='/showcaptcha'></form></html>"),
    ],
)
def test_captcha_is_a_source_error(captcha):
    source = YandexNewsSource(httpx.Client(transport=httpx.MockTransport(lambda r: captcha)))

    with pytest.raises(SourceError, match="капч"):
        found(source, "ставка")


def test_unavailable_yandex_is_a_source_error():
    source = YandexNewsSource(
        httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(503)))
    )

    with pytest.raises(SourceError):
        found(source, "ставка")


def note_dated(value) -> dict:
    return {
        **doc("Заметка", "https://site.ru/1", (2026, 10, 21)),
        "studioDocumentStats": {"docPubDate": value},
    }


@pytest.mark.parametrize(
    "payload",
    [
        [],
        {"data": None},
        page(note_dated("вчера")),
        page(note_dated(timestamp(2026, 10, 21) * 1000)),  # миллисекунды вместо секунд
    ],
)
def test_unknown_answer_format_is_a_source_error(payload):
    source = YandexNewsSource(
        httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=payload)))
    )

    with pytest.raises(SourceError, match="формат"):
        found(source, "ставка")


def test_network_error_is_a_source_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timed out", request=request)

    source = YandexNewsSource(httpx.Client(transport=httpx.MockTransport(handler)))

    with pytest.raises(SourceError, match="timed out"):
        found(source, "ставка")

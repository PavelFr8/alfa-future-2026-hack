import socket

import httpx
import pytest

from apps.news.application.ports import FetchError
from apps.news.infrastructure.article_fetcher import ArticleDownloader, check_public_url

ORIGINAL_URL = "https://www.interfax.ru/business/1"
PAGE = "<html><body><article><p>Текст статьи о ставке.</p></article></body></html>"

# Тесты не ходят в настоящий DNS. IP-адреса «резолвятся» сами в себя.
FAKE_DNS = {
    "www.interfax.ru": ["93.184.216.34"],
    "www.rbc.ru": ["93.184.216.35"],
    "localhost": ["127.0.0.1"],
    "db.": ["172.18.0.2"],
    "evil.example": ["93.184.216.36", "10.0.0.7"],
}


def fake_resolve(host: str, port: int) -> list[str]:
    return FAKE_DNS.get(host, [host])


def html_response(body: str = PAGE) -> httpx.Response:
    return httpx.Response(200, text=body, headers={"content-type": "text/html; charset=utf-8"})


def make_fetcher(handler) -> ArticleDownloader:
    return ArticleDownloader(
        httpx.Client(transport=httpx.MockTransport(handler)),
        extract=lambda html: "Текст статьи о ставке." if b"<article>" in html else None,
        resolve=fake_resolve,
    )


def test_fetch_downloads_page_and_extracts_text():
    requested = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        return html_response()

    article = make_fetcher(handler).fetch(ORIGINAL_URL)

    assert requested == [ORIGINAL_URL]
    assert article.url == ORIGINAL_URL
    assert article.text == "Текст статьи о ставке."


def test_fetch_follows_redirects_and_returns_final_address():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/business/1":
            return httpx.Response(301, headers={"location": "/business/1/amp"})
        return html_response()

    article = make_fetcher(handler).fetch(ORIGINAL_URL)

    assert article.url == "https://www.interfax.ru/business/1/amp"
    assert article.text


def test_fetch_keeps_link_when_page_is_unavailable():
    article = make_fetcher(lambda request: httpx.Response(403)).fetch(ORIGINAL_URL)

    assert article.url == ORIGINAL_URL
    assert article.text is None


def test_redirect_without_location_counts_as_unavailable_page():
    article = make_fetcher(lambda request: httpx.Response(302)).fetch(ORIGINAL_URL)

    assert article.url == ORIGINAL_URL
    assert article.text is None


def test_fetch_ignores_pages_that_are_not_html():
    pdf = httpx.Response(200, content=b"%PDF", headers={"content-type": "application/pdf"})

    article = make_fetcher(lambda request: pdf).fetch(ORIGINAL_URL)

    assert article.text is None


def test_network_errors_become_fetch_errors():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timed out", request=request)

    with pytest.raises(FetchError, match="timed out"):
        make_fetcher(handler).fetch(ORIGINAL_URL)


def test_fetch_refuses_redirect_into_internal_network():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "http://evil.example/"})

    with pytest.raises(FetchError, match="Внутренний адрес"):
        make_fetcher(handler).fetch(ORIGINAL_URL)


def test_fetch_gives_up_after_too_many_redirects():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "/again"})

    with pytest.raises(FetchError, match="Слишком много редиректов"):
        make_fetcher(handler).fetch(ORIGINAL_URL)


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/admin",
        "http://10.0.0.5/",
        "http://192.168.1.1/",
        "http://localhost/",
        "http://db./",
        "http://evil.example/",
        "http://[::1]/",
        "http://[::ffff:127.0.0.1]/",
        "http://example.com:5432/",
        "file:///etc/passwd",
        "ftp://example.com/file",
    ],
)
def test_check_public_url_rejects_internal_and_unsupported_addresses(url):
    with pytest.raises(FetchError):
        check_public_url(url, fake_resolve)


def test_check_public_url_accepts_ordinary_sites():
    check_public_url("https://www.interfax.ru/business/1", fake_resolve)
    check_public_url("http://93.184.216.34/page", fake_resolve)


def test_check_public_url_fails_on_unknown_host():
    def no_such_host(host: str, port: int) -> list[str]:
        raise socket.gaierror("Name or service not known")

    with pytest.raises(FetchError, match="Не удалось найти адрес"):
        check_public_url("https://no-such-site.example/", no_such_host)

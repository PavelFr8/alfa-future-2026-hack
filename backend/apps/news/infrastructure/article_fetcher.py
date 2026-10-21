"""Оригинал статьи по ссылке из Google News: настоящий адрес и текст."""

import ipaddress
import socket
from collections.abc import Callable
from urllib.parse import urljoin, urlsplit

import httpx
import trafilatura
from googlenewsdecoder import gnewsdecoder

from ..application.ports import FetchedArticle, FetchError

MAX_PAGE_BYTES = 3_000_000
MAX_TEXT_CHARS = 20_000
MAX_REDIRECTS = 5
WEB_PORTS = (None, 80, 443)


def extract_text(html: bytes) -> str | None:
    return trafilatura.extract(html, favor_precision=True, include_comments=False)


def resolve_host(host: str, port: int) -> list[str]:
    return [info[4][0] for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]


class GoogleNewsArticleFetcher:
    def __init__(
        self,
        client: httpx.Client,
        decode: Callable[[str], dict] = gnewsdecoder,
        extract: Callable[[bytes], str | None] = extract_text,
        resolve: Callable[[str, int], list[str]] = resolve_host,
    ) -> None:
        self._client = client
        self._decode = decode
        self._extract = extract
        self._resolve = resolve

    def fetch(self, source_link: str) -> FetchedArticle:
        try:
            url, html = self._download(self._original_url(source_link))
        except httpx.HTTPError as error:
            raise FetchError(f"Не удалось скачать статью: {error}") from error
        text = self._extract(html) if html else None
        return FetchedArticle(url=url, text=text[:MAX_TEXT_CHARS] if text else None)

    def _original_url(self, link: str) -> str:
        if urlsplit(link).hostname != "news.google.com":
            return link
        result = self._decode(link)
        if not result.get("success"):
            raise FetchError(f"Не удалось расшифровать ссылку Google News: {result.get('message')}")
        return result["decoded_url"]

    def _download(self, url: str) -> tuple[str, bytes | None]:
        # Редиректы проходим сами, чтобы проверить каждый адрес: ссылки приходят извне.
        for _ in range(MAX_REDIRECTS + 1):
            check_public_url(url, self._resolve)
            with self._client.stream("GET", url) as response:
                location = response.headers.get("location")
                if response.is_redirect and location:
                    url = urljoin(url, location)
                    continue
                if response.status_code != 200:
                    return url, None
                if "html" not in response.headers.get("content-type", ""):
                    return url, None
                return url, _read_limited(response)
        raise FetchError(f"Слишком много редиректов: {url}")


def check_public_url(url: str, resolve: Callable[[str, int], list[str]] = resolve_host) -> None:
    """Не пускаем запросы во внутреннюю сеть (БД, сервисы compose) и на странные схемы и порты.

    Смотрим, во что хост резолвится на самом деле. От DNS rebinding это не защищает:
    проверка и соединение резолвят имя по отдельности. Для прототипа это приемлемо.
    """
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.scheme not in ("http", "https") or not host:
        raise FetchError(f"Неподдерживаемая ссылка: {url}")
    try:
        port = parts.port
    except ValueError:
        port = -1
    if port not in WEB_PORTS:
        raise FetchError(f"Неподдерживаемый порт: {url}")

    try:
        addresses = resolve(host, port or 443)
    except OSError as error:
        raise FetchError(f"Не удалось найти адрес {host}: {error}") from error
    for address in addresses:
        ip = ipaddress.ip_address(address.split("%")[0])
        ip = getattr(ip, "ipv4_mapped", None) or ip  # ::ffff:127.0.0.1 → 127.0.0.1
        if not ip.is_global:
            raise FetchError(f"Внутренний адрес: {url}")


def _read_limited(response: httpx.Response) -> bytes:
    chunks, size = [], 0
    for chunk in response.iter_bytes():
        size += len(chunk)
        if size > MAX_PAGE_BYTES:
            break
        chunks.append(chunk)
    return b"".join(chunks)

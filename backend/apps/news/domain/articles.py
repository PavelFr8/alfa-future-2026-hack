import hashlib
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from urllib.parse import urlsplit, urlunsplit

TRACKING_PARAMS = frozenset({"oc", "fbclid", "gclid", "yclid"})


class EnrichStatus(StrEnum):
    PENDING = "pending"  # текст ещё не скачивали
    DONE = "done"  # есть оригинальная ссылка и текст
    NO_TEXT = "no_text"  # ссылку нашли, а текст со страницы достать не удалось
    FAILED = "failed"  # не удалось даже получить оригинальную ссылку


@dataclass(frozen=True)
class RawArticle:
    """Статья в том виде, в каком её отдаёт поиск: заголовок, источник и дата, без текста."""

    source_link: str
    title: str
    source_name: str
    source_domain: str
    published_at: datetime
    summary: str = ""  # анонс из ленты, если источник его даёт


def strip_tracking_params(link: str) -> str:
    """Убирает из ссылки метки вроде utm_source, которые дописывают агрегаторы.

    Остальные параметры не раскодируем: часть сайтов пишет их в cp1251, и после
    пересборки ссылка вела бы на другую страницу.
    """
    parts = urlsplit(link.strip())
    kept = [pair for pair in parts.query.split("&") if pair and not _is_tracking(pair)]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "&".join(kept), parts.fragment))


def _is_tracking(pair: str) -> bool:
    name = pair.split("=", 1)[0]
    return name in TRACKING_PARAMS or name.startswith("utm_")


def article_id(link: str) -> str:
    """Стабильный id статьи по ссылке, без учёта меток, порядка параметров и регистра хоста."""
    parts = urlsplit(strip_tracking_params(link))
    query = "&".join(sorted(parts.query.split("&")))
    canonical = urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path, query, ""))
    return "art_" + hashlib.sha256(canonical.encode()).hexdigest()[:16]


def story_id(article_id: str) -> str:
    """Событие получает id своей первой статьи."""
    return "evt_" + article_id.removeprefix("art_")


def make_lead(text: str | None, max_chars: int = 300) -> str:
    if not text:
        return ""
    first_paragraph = text.strip().split("\n", 1)[0].strip()
    if len(first_paragraph) <= max_chars:
        return first_paragraph
    cut = first_paragraph[:max_chars].rsplit(" ", 1)[0]
    return cut.rstrip(" ,.;:") + "…"

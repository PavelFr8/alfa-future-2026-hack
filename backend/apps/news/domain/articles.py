import hashlib
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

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


def article_id(link: str) -> str:
    """Стабильный id статьи по ссылке, без учёта меток вроде utm_source."""
    parts = urlsplit(link.strip())
    params = [
        (name, value)
        for name, value in parse_qsl(parts.query, keep_blank_values=True)
        if name not in TRACKING_PARAMS and not name.startswith("utm_")
    ]
    canonical = urlunsplit(
        (parts.scheme.lower(), parts.netloc.lower(), parts.path, urlencode(sorted(params)), "")
    )
    return "art_" + hashlib.sha256(canonical.encode()).hexdigest()[:16]


def story_id(article_id: str) -> str:
    """Событие получает id своей первой статьи."""
    return "evt_" + article_id.removeprefix("art_")


def clean_title(title: str, source_name: str) -> str:
    # Google News дописывает к заголовку « - Издание».
    title = title.strip()
    suffix = f" - {source_name}"
    if source_name and title.endswith(suffix):
        return title.removesuffix(suffix).strip()
    return title


def make_lead(text: str | None, max_chars: int = 300) -> str:
    if not text:
        return ""
    first_paragraph = text.strip().split("\n", 1)[0].strip()
    if len(first_paragraph) <= max_chars:
        return first_paragraph
    cut = first_paragraph[:max_chars].rsplit(" ", 1)[0]
    return cut.rstrip(" ,.;:") + "…"

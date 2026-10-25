"""Проверка ответа агента: каждое утверждение должно опираться на настоящую статью."""

import re
from dataclasses import dataclass

from .brief import Brief

SECTIONS = ("highlights", "risks", "opportunities", "actions")
MAX_SUGGESTED_QUESTIONS = 4
CITATION = re.compile(r"[ \t]?\[((?:art_[0-9a-f]+|BANK_[A-Za-z0-9_]+))\]")


@dataclass(frozen=True)
class CheckedSummary:
    content: dict
    links: int  # сколько ссылок на события и статьи подтвердилось
    dropped: int  # сколько пунктов выброшено: им не на что опереться
    article_ids: tuple[str, ...]  # статьи, на которые ссылается сводка, в порядке появления


def keep_supported(draft: dict, brief: Brief) -> CheckedSummary:
    """Оставляет в сводке агента только то, что опирается на события и статьи из брифа.

    Агент может ошибиться и сослаться на событие, которого не было. Такой пункт клиент
    не увидит: лучше меньше выводов, чем выводы из ниоткуда.
    """
    known_events = {event.id for event in brief.events}
    known_articles = {article.id for event in brief.events for article in event.articles}
    links = dropped = 0

    events = []
    for item in draft.get("events", []):
        article_ids = [i for i in item.get("article_ids", []) if i in known_articles]
        if item.get("id") not in known_events or not article_ids:
            dropped += 1
            continue
        links += len(article_ids)
        events.append({**item, "article_ids": article_ids})

    kept_events = {event["id"] for event in events}
    content = {
        "title": draft.get("title", ""),
        # Вступление ИИ-агент пишет только по уже проверенным выводам, ссылок в нём нет.
        "overview": draft.get("overview", ""),
        "events": events,
        "suggested_questions": list(draft.get("suggested_questions", []))[:MAX_SUGGESTED_QUESTIONS],
    }
    for section in SECTIONS:
        content[section] = []
        for item in draft.get(section, []):
            event_ids = [i for i in item.get("event_ids", []) if i in kept_events]
            if not event_ids:
                dropped += 1
                continue
            links += len(event_ids)
            content[section].append({**item, "event_ids": event_ids})

    article_ids = tuple(dict.fromkeys(i for event in events for i in event["article_ids"]))
    return CheckedSummary(content, links, dropped, article_ids)


def number_citations(text: str, known: dict[str, dict]) -> tuple[str, list[dict]]:
    """«[art_1f…]» в тексте ответа → «[1]» и список источников в том же порядке.

    Ссылки на неизвестные статьи из текста убираются.
    """
    order: list[str] = []

    def replace(match: re.Match) -> str:
        article_id = match.group(1)
        if article_id not in known:
            return ""
        if article_id not in order:
            order.append(article_id)
        return f" [{order.index(article_id) + 1}]"

    numbered = CITATION.sub(replace, text)
    return numbered, [known[article_id] for article_id in order]

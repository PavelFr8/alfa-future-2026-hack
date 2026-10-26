"""Ответы на подсказанные вопросы — из выводов сводки, которые уже прошли ревью.

Подсказки в чате (frontend/src/views/chat.js) спрашивают о том, что в сводке уже есть:
главный риск, первые действия, аналитику банка. Такой ответ собирает код из одобренных
карточек, без нового вызова модели, поэтому в нём нет непроверенных чисел и тезисов.
Остальные вопросы, в том числе сценарий ставки, по-прежнему разбирает агент.
"""

import re

MAIN_RISK = "какой риск для моей компании сейчас главный"
FIRST_ACTIONS = "какие действия стоит сделать в первую очередь"
BANK_ANALYTICS = "на какую аналитику альфа-банка опираются выводы"
FIRST_ACTIONS_SHOWN = 3
CHECKED = "Ответ собран из выводов сводки, которые уже прошли проверку ревьюером."


def answer_from_summary(question: str, summary: dict) -> str | None:
    """Готовый ответ на подсказанный вопрос или None, если вопрос для агента."""
    report = summary.get("expert_analysis") or {}
    drafts = {card["id"]: card["grounding"]["draft"] for card in report.get("findings", [])}
    risks = [drafts[item["id"]] for item in summary.get("risks", []) if item["id"] in drafts]
    chances = [
        drafts[item["id"]] for item in summary.get("opportunities", []) if item["id"] in drafts
    ]
    if not risks and not chances:
        return None
    asked = normalized(question)
    if asked == MAIN_RISK:
        return main_risk(risks, chances, report)
    if asked == FIRST_ACTIONS:
        return first_actions(risks + chances, report)
    if asked == BANK_ANALYTICS:
        return bank_analytics(risks + chances, report)
    return None


def normalized(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower().replace("ё", "е")).strip(" ?!.")


def main_risk(risks, chances, report):
    if risks:
        card = risks[0]
        lines = ["## Коротко", card["client_takeaway"]]
    else:
        card = chances[0]
        lines = [
            "## Коротко",
            "Подтверждённых рисков в сводке нет. Главное сейчас — возможность: "
            + card["client_takeaway"],
        ]
    lines += ["", "## Что сделать", f"- {card['decision']}", f"- {card['verification']}"]
    return finish(lines, [card], report)


def first_actions(cards, report):
    chosen = cards[:FIRST_ACTIONS_SHOWN]
    lines = ["## Коротко", f"В первую очередь: {chosen[0]['decision']}", "", "## Что сделать"]
    lines += [f"- {card['decision']}" for card in chosen[1:]]
    lines += ["", "## Как проверить результат", f"- {chosen[0]['verification']}"]
    return finish(lines, chosen, report)


def bank_analytics(cards, report):
    quoted = [card for card in cards if card.get("bank_evidence")]
    if not quoted:
        return finish(
            [
                "## Коротко",
                "Выводы этой сводки не опираются на аналитику Альфа-Банка: к её событиям "
                "в материалах банка не нашлось подходящих страниц.",
            ],
            [],
            report,
        )
    banks = {source["source_id"]: source for source in report.get("bank_sources", [])}
    titles = list(
        dict.fromkeys(
            banks[evidence["source_id"]]["title"]
            for card in quoted
            for evidence in card["bank_evidence"]
            if evidence["source_id"] in banks
        )
    )
    lines = [
        "## Коротко",
        "Выводы сводки опираются на материалы Альфа-Банка: " + ", ".join(titles) + ".",
    ]
    return finish(lines, quoted, report)


def finish(lines, cards, report):
    """Цитаты банка и ссылки на статьи — тем же видом, что у ответов агента."""
    banks = {source["source_id"]: source for source in report.get("bank_sources", [])}
    quotes = list(
        dict.fromkeys(
            (evidence["quote"], evidence["source_id"])
            for card in cards
            for evidence in card.get("bank_evidence", [])
            if evidence["source_id"] in banks
        )
    )
    if quotes:
        lines += ["", "## Аналитика Альфа-Банка"]
    for quote, source_id in quotes:
        source = banks[source_id]
        label = source.get("date_label") or source.get("published_at", "")[:10]
        lines += ["", f"«{quote}» — {label}, стр. {source['page']}. [{source_id}]"]
    fact_ids = {fact_id for card in cards for fact_id in card.get("fact_ids", [])}
    articles = list(
        dict.fromkeys(
            evidence["source_id"]
            for fact in report.get("facts", [])
            if fact["id"] in fact_ids
            for evidence in fact["evidence"]
        )
    )
    if articles:
        lines += ["", "## Источники новостей", " ".join(f"[{sid}]" for sid in articles)]
    lines += ["", CHECKED]
    return "\n\n".join(lines)

"""Черновой агент без ИИ: оценивает события по словарю и пишет выводы по шаблонам.

Он нужен, пока нет настоящего агента: с ним на настоящих новостях работают фронт, стриминг
шагов и проверка ссылок. Настоящий агент реализует тот же контракт (application/brief.py),
и в container.py достаточно поменять одну строку. Фронт по generator="draft" честно
предупреждает клиента, что выводы черновые.
"""

from collections import defaultdict
from datetime import datetime

from apps.accounts.models import Role
from apps.news.domain.dedup import meaningful_words, similarity, stem, title_tokens

from ..application.brief import Brief, BriefEvent, BriefTopic, NewsLookup, Question
from ..application.progress import RunProgress, StepStatus
from ..application.wording import count, day_month, lower_first, shorten

TOP_EVENTS = 12
HIGHLIGHTS = 3
MAX_FINDINGS = 4
MAX_ACTIONS = 4
MAX_QUESTIONS = 3
ENOUGH_MATCHES = 2
# Заметки «курс доллара на 22 октября» и «на 23 октября» отличаются только числами:
# для сводки это одно и то же, оставляем самую важную.
SAME_STORY = 0.6
# Слова, которые есть почти в любом вопросе и ничего не говорят о его теме.
FILLER = frozenset(
    stem(word)
    for word in "подробнее расскажи расскажите что как какие какой какая есть происходит про "
    "это нас нам мне сейчас будет скажется".split()
)

# Основы слов, по которым видно, хорошая новость для бизнеса или плохая. Грубо, зато прозрачно.
RISK_MARKERS = (
    "санкц", "запрет", "огранич", "штраф", "дефицит", "подорож", "повысил", "повышен",
    "рост цен", "ужесточ", "паден", "снижение спроса", "сокращ", "убыт", "банкрот",
    "задерж", "пошлин", "дорож", "кризис", "отзыв",
)  # fmt: skip
OPPORTUNITY_MARKERS = (
    "снизил", "снижение ставк", "снижение ключев", "поддержк", "льгот", "субсид",
    "рост спроса", "рост продаж", "расшир", "упрощ", "инвестиц", "новых рынк",
    "соглашени", "рекорд", "открыл",
)  # fmt: skip

# Темы, которые роли важнее остальных: их события поднимаются выше.
ROLE_TOPICS = {
    Role.CFO: {"macro:key_rate", "macro:credit", "macro:fx_rub", "macro:deposits"},
    Role.ACCOUNTANT: {"macro:taxes", "macro:labor", "macro:inflation"},
    Role.PROCUREMENT: {"macro:sanctions", "macro:fx_rub", "macro:inflation"},
}
ROLE_KINDS = {
    Role.PROCUREMENT: {"trade"},
    Role.ENGINEER: {"industry"},
    Role.CEO: {"industry"},
}
ROLE_BOOST = 1.5

THEMES = {
    "macro:key_rate": "Стоимость заёмных денег",
    "macro:credit": "Условия кредитования",
    "macro:fx_rub": "Курс рубля и валютные расчёты",
    "macro:sanctions": "Ограничения во внешней торговле",
    "macro:inflation": "Рост цен и издержек",
    "macro:taxes": "Налоговая нагрузка",
    "macro:labor": "Расходы на персонал",
    "macro:deposits": "Доходность свободных денег",
}
ACTIONS = {
    "macro:key_rate": "Посчитать, как ставка скажется на платежах по кредитам и лизингу",
    "macro:credit": "Сравнить новые условия кредитования с действующими договорами",
    "macro:fx_rub": "Проверить валютную позицию и сроки расчётов по контрактам",
    "macro:sanctions": "Проверить контрагентов и маршруты поставок на новые ограничения",
    "macro:inflation": "Пересмотреть закупочные цены и прайс-лист с учётом инфляции",
    "macro:taxes": "Обсудить с бухгалтерией, что меняется в налогах",
    "macro:labor": "Сверить зарплаты с рынком, чтобы не потерять сотрудников",
    "macro:deposits": "Проверить, где выгоднее разместить свободные деньги",
}
SUGGESTED_QUESTIONS = {
    Role.CEO: ("Что обсудить на ближайшем совещании?", "Какие возможности проверить первыми?"),
    Role.CFO: ("Как это скажется на стоимости долга?", "Что происходит с курсом рубля?"),
    Role.ACCOUNTANT: ("Что меняется в налогах?", "Что нового на рынке труда?"),
    Role.PROCUREMENT: (
        "Что с поставками и ценами закупок?",
        "Есть ли новые ограничения во внешней торговле?",
    ),
    Role.ENGINEER: (
        "Какие новости отрасли важны для производства?",
        "Что пишут о поставщиках оборудования?",
    ),
}
LEVEL_ORDER = {"high": 0, "medium": 1, "low": 2}
LEVEL_WORDS = {
    "risks": {"high": "высокий риск", "medium": "средний риск", "low": "низкий риск"},
    "opportunities": {
        "high": "большой потенциал",
        "medium": "заметный потенциал",
        "low": "небольшой потенциал",
    },
}


def impact_of(event: BriefEvent) -> str:
    """risk, opportunity или neutral — по словам в заголовке и анонсе."""
    text = f"{event.title} {event.lead}".lower()
    risk = sum(marker in text for marker in RISK_MARKERS)
    chance = sum(marker in text for marker in OPPORTUNITY_MARKERS)
    if risk > chance:
        return "risk"
    if chance > risk:
        return "opportunity"
    return "neutral"


def topic_words(question: str) -> str:
    """Слова вопроса, по которым есть смысл искать: «Что с курсом рубля?» → «курсом рубля»."""
    return " ".join(word for word in meaningful_words(question) if stem(word) not in FILLER)


def wording(title: str) -> frozenset[str]:
    """Слова заголовка без чисел и дат — по ним видно, что заметки об одном и том же."""
    return frozenset(token for token in title_tokens(title) if not any(c.isdigit() for c in token))


def is_own_industry(topic: BriefTopic) -> bool:
    return topic.kind == "industry" and topic.weight >= 1.0


def theme_of(topic: BriefTopic) -> str:
    if topic.id in THEMES:
        return THEMES[topic.id]
    if topic.kind == "trade":
        return f"Торговля: {topic.title}"
    if topic.kind == "industry":
        prefix = "Отрасль" if is_own_industry(topic) else "Контрагенты"
        return f"{prefix}: {topic.title}"
    if topic.kind == "region":
        return f"Регион: {topic.title}"
    return topic.title


def action_for(topic: BriefTopic) -> str:
    if topic.id in ACTIONS:
        return ACTIONS[topic.id]
    if topic.kind == "trade":
        return f"Проверить условия поставок и расчётов по стране «{topic.title}»"
    if is_own_industry(topic):
        return "Сравнить свои показатели с тем, что происходит в отрасли"
    if topic.kind == "industry":
        return f"Оценить устойчивость ключевых контрагентов из отрасли «{topic.title}»"
    if topic.kind == "region":
        return "Учесть региональные новости в планах на квартал"
    return f"Разобраться в теме «{topic.title}» подробнее"


def level_of(topic: BriefTopic, events: int) -> str:
    if topic.weight >= 0.8 and events >= 2:
        return "high"
    if topic.weight >= 0.6 or events >= 2:
        return "medium"
    return "low"


class DraftAgent:
    name = "draft"
    summary_steps = (("impact", "Влияние на компанию"), ("findings", "Риски и возможности"))
    answer_steps = (("lookup", "Поиск в сводке"), ("compose", "Ответ"))

    def write_summary(self, brief: Brief, progress: RunProgress) -> dict:
        progress.step("impact", StepStatus.RUNNING, "Оцениваю влияние на компанию")
        events = [self._describe(event, brief) for event in self._top_events(brief)]
        risky = sum(event["impact"] == "risk" for event in events)
        promising = sum(event["impact"] == "opportunity" for event in events)
        progress.step(
            "impact",
            StepStatus.DONE,
            "Влияние на компанию оценено",
            detail=f"С учётом роли «{brief.role_title}»: "
            f"{count(risky, 'событие', 'события', 'событий')} с риском, "
            f"{promising} с возможностями",
        )

        progress.step("findings", StepStatus.RUNNING, "Формулирую риски и возможности")
        risks = self._findings(events, brief, "risk")
        opportunities = self._findings(events, brief, "opportunity")
        progress.step(
            "findings",
            StepStatus.DONE,
            f"{count(len(risks), 'риск', 'риска', 'рисков')} и "
            f"{count(len(opportunities), 'возможность', 'возможности', 'возможностей')}",
        )
        return {
            "title": self._title(brief, risks, opportunities),
            "highlights": self._highlights(events),
            "events": events,
            "risks": risks,
            "opportunities": opportunities,
            "actions": self._actions(risks + opportunities),
            "suggested_questions": self._questions(brief, risks),
        }

    def answer(self, question: Question, news: NewsLookup, progress: RunProgress) -> dict:
        progress.step("lookup", StepStatus.RUNNING, "Ищу ответ в сводке")
        finding = self._finding_in(question)
        matched = (
            self._finding_events(question, finding) if finding else self._matching_events(question)
        )
        if matched:
            related = count(
                len(matched), "подходящее событие", "подходящих события", "подходящих событий"
            )
            progress.step("lookup", StepStatus.DONE, f"В сводке {related}")
        else:
            progress.step("lookup", StepStatus.DONE, "В сводке прямого ответа нет")

        fresh: list[BriefEvent] = []
        query = topic_words(question.text)
        if not finding and len(matched) < ENOUGH_MATCHES and query:
            progress.check_cancelled()
            progress.step(
                "search", StepStatus.RUNNING, f"Ищу свежие новости: «{shorten(query, 60)}»"
            )
            # Поиск по словам отдаёт и случайные совпадения: оставляем новости с общими словами.
            words = title_tokens(query)
            fresh = [event for event in news.search(query) if words & title_tokens(event.title)]
            if fresh:
                found = count(len(fresh), "новость", "новости", "новостей")
                progress.step("search", StepStatus.DONE, f"Найдено {found}")
            else:
                progress.step("search", StepStatus.WARNING, "Свежих новостей не нашлось")

        progress.step("compose", StepStatus.RUNNING, "Формулирую ответ")
        text = self._compose(finding, matched, fresh)
        progress.step("compose", StepStatus.DONE, "Ответ готов")
        article_ids = [e["article_ids"][0] for e in matched] + [e.articles[0].id for e in fresh]
        return {"text": text, "article_ids": article_ids}

    def _compose(
        self, finding: tuple[str, dict] | None, matched: list[dict], fresh: list[BriefEvent]
    ) -> str:
        lines = [
            f"- {event['title']} — {day_month(datetime.fromisoformat(event['date']))} "
            f"[{event['article_ids'][0]}]"
            for event in matched
        ]
        lines += [
            f"- {event.title} — {event.articles[0].publisher}, "
            f"{day_month(event.published_at)} [{event.articles[0].id}]"
            for event in fresh
        ]
        if finding:
            kind, item = finding
            intro = (
                f"«{item['title']}» — {LEVEL_WORDS[kind][item['level']]}. {item['description']}"
                f"\n\nЧто сделать: {lower_first(item['action'])}.\n\nНа чём основано:"
            )
        elif lines:
            intro = "Вот что есть по вашему вопросу:"
        else:
            return (
                "Ни в сводке, ни в свежих новостях ничего не нашлось по этому вопросу. "
                "Попробуйте спросить иначе — например, назовите страну, товар или отрасль."
            )
        return intro + "\n\n" + "\n".join(lines)

    def _top_events(self, brief: Brief) -> list[BriefEvent]:
        """Самые важные события с поправкой на роль: финансисту — ставки, закупщику — торговля.

        Заметки, которые отличаются только числами, считаем одним событием.
        """
        focus_topics = ROLE_TOPICS.get(brief.role, set())
        focus_kinds = ROLE_KINDS.get(brief.role, set())

        def score(event: BriefEvent) -> float:
            topics = [brief.topic(topic_id) for topic_id in event.topic_ids]
            in_focus = any(
                topic and (topic.id in focus_topics or topic.kind in focus_kinds)
                for topic in topics
            )
            return event.score * (ROLE_BOOST if in_focus else 1.0)

        chosen: list[BriefEvent] = []
        seen: list[frozenset[str]] = []
        for event in sorted((e for e in brief.events if e.articles), key=score, reverse=True):
            words = wording(event.title)
            if any(similarity(words, other) >= SAME_STORY for other in seen):
                continue
            chosen.append(event)
            seen.append(words)
            if len(chosen) == TOP_EVENTS:
                break
        return chosen

    def _highlights(self, events: list[dict]) -> list[dict]:
        """По одному событию на тему, сначала те, где есть риск или возможность."""
        ordered = sorted(events, key=lambda event: event["impact"] == "neutral")
        highlights, topics = [], set()
        for event in ordered:
            topic_id = event["topic"]["id"] if event["topic"] else event["id"]
            if topic_id in topics:
                continue
            topics.add(topic_id)
            highlights.append(
                {"text": event["title"], "impact": event["impact"], "event_ids": [event["id"]]}
            )
            if len(highlights) == HIGHLIGHTS:
                break
        return highlights

    def _describe(self, event: BriefEvent, brief: Brief) -> dict:
        topics = [t for t in (brief.topic(topic_id) for topic_id in event.topic_ids) if t]
        topic = max(topics, key=lambda t: t.weight) if topics else None
        why = f"{topic.title} — {lower_first(topic.reasons[0])}" if topic and topic.reasons else ""
        return {
            "id": event.id,
            "title": event.title,
            "date": event.published_at.isoformat(),
            "summary": event.lead,
            "topic": {"id": topic.id, "title": topic.title} if topic else None,
            "impact": impact_of(event),
            "why_it_matters": why,
            "article_ids": [article.id for article in event.articles],
        }

    def _findings(self, events: list[dict], brief: Brief, impact: str) -> list[dict]:
        by_topic: dict[str, list[dict]] = defaultdict(list)
        for event in events:
            if event["impact"] == impact and event["topic"]:
                by_topic[event["topic"]["id"]].append(event)

        findings = []
        for topic_id, related in by_topic.items():
            topic = brief.topic(topic_id)
            findings.append(
                {
                    "title": theme_of(topic),
                    "description": f"{count(len(related), 'событие', 'события', 'событий')} "
                    f"за период. Главное — «{related[0]['title']}».",
                    "level": level_of(topic, len(related)),
                    "event_ids": [event["id"] for event in related],
                    "action": action_for(topic),
                }
            )
        findings.sort(key=lambda item: (LEVEL_ORDER[item["level"]], -len(item["event_ids"])))
        return findings[:MAX_FINDINGS]

    def _actions(self, findings: list[dict]) -> list[dict]:
        actions = {}
        for finding in findings:
            actions.setdefault(finding["action"], finding["event_ids"])
        return [
            {"title": title, "event_ids": event_ids}
            for title, event_ids in list(actions.items())[:MAX_ACTIONS]
        ]

    def _title(self, brief: Brief, risks: list[dict], opportunities: list[dict]) -> str:
        if not risks and not opportunities:
            return f"{brief.company_title}: главные события"
        return (
            f"{brief.company_title}: {count(len(risks), 'риск', 'риска', 'рисков')} и "
            f"{count(len(opportunities), 'возможность', 'возможности', 'возможностей')}"
        )

    def _questions(self, brief: Brief, risks: list[dict]) -> list[str]:
        questions = list(SUGGESTED_QUESTIONS.get(brief.role, ()))
        if risks:
            questions.insert(0, f"Подробнее про «{risks[0]['title']}»")
        return questions[:MAX_QUESTIONS]

    def _finding_in(self, question: Question) -> tuple[str, dict] | None:
        """Риск или возможность, о которой спрашивают по названию: «Подробнее про «…»»."""
        text = question.text.lower()
        for kind in ("risks", "opportunities"):
            for finding in question.summary.get(kind, []):
                if finding["title"].lower() in text:
                    return kind, finding
        return None

    def _finding_events(self, question: Question, finding: tuple[str, dict]) -> list[dict]:
        events = {event["id"]: event for event in question.summary.get("events", [])}
        return [events[event_id] for event_id in finding[1]["event_ids"] if event_id in events]

    def _matching_events(self, question: Question) -> list[dict]:
        """События сводки, в заголовке или анонсе которых есть слова из вопроса."""
        words = title_tokens(question.text) - FILLER
        scored = []
        for event in question.summary.get("events", []):
            overlap = len(words & title_tokens(f"{event['title']} {event.get('summary', '')}"))
            if overlap:
                scored.append((overlap, event))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [event for _, event in scored[:4]]

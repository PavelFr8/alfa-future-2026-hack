from datetime import UTC, date, datetime

import pytest

from apps.accounts.models import Role
from apps.summaries.application.brief import (
    Brief,
    BriefArticle,
    BriefEvent,
    BriefTopic,
    Question,
)
from apps.summaries.infrastructure.draft_agent import DraftAgent, impact_of

NOW = datetime(2026, 10, 21, 12, 0, tzinfo=UTC)
KEY_RATE = BriefTopic("macro:key_rate", "Ключевая ставка ЦБ", "macro", 0.9, ("Есть кредит",))
TURKEY = BriefTopic("trade:turtsiya", "Турция", "trade", 0.8, ("Внешняя торговля: Турция",))


class RecordingProgress:
    def __init__(self) -> None:
        self.steps: list[tuple[str, str, str]] = []

    def step(self, step_id, status, title, detail="", **extra) -> None:
        self.steps.append((step_id, status, title))

    def check_cancelled(self) -> None:
        pass


class FakeLookup:
    def __init__(self, events: list[BriefEvent]) -> None:
        self.events = events
        self.queries: list[str] = []

    def search(self, text: str) -> list[BriefEvent]:
        self.queries.append(text)
        return self.events


def event(event_id: str, title: str, topic: BriefTopic, score: float = 1.0) -> BriefEvent:
    source = BriefArticle(f"art_{event_id}", title, "Интерфакс", "interfax.ru", "https://x.ru", NOW)
    return BriefEvent(event_id, title, "", "", NOW, (topic.id,), score, (source,))


def brief(role: Role, *events: BriefEvent) -> Brief:
    return Brief(
        company_id="U_1",
        company_title="Сеть магазинов одежды",
        industry="Торговля розничная одеждой",
        region="Москва",
        role=role,
        role_title=role.label,
        period_from=date(2026, 9, 21),
        period_to=date(2026, 10, 21),
        topics=(KEY_RATE, TURKEY),
        events=events,
    )


@pytest.mark.parametrize(
    ("title", "impact"),
    [
        ("ЦБ повысил ключевую ставку", "risk"),
        ("Турция ввела запрет на ввоз тканей", "risk"),
        ("ЦБ снизил ставку впервые за год", "opportunity"),
        ("Правительство расширило льготы для экспортёров", "opportunity"),
        ("Рубль укрепился к доллару", "neutral"),
    ],
)
def test_impact_is_read_from_the_headline(title, impact):
    assert impact_of(event("e", title, KEY_RATE)) == impact


@pytest.mark.parametrize(
    ("role", "first"),
    [(Role.CFO, "ЦБ повысил ставку"), (Role.PROCUREMENT, "Турция подняла пошлины")],
)
def test_role_moves_its_topics_to_the_top(role, first):
    events = (
        event("rate", "ЦБ повысил ставку", KEY_RATE),
        event("trade", "Турция подняла пошлины", TURKEY),
    )

    summary = DraftAgent().write_summary(brief(role, *events), RecordingProgress())

    assert summary["highlights"][0]["text"] == first


def test_findings_group_events_by_topic_and_explain_why_it_matters():
    events = (
        event("a", "ЦБ повысил ставку", KEY_RATE),
        event("b", "Банки повысили ставки по кредитам", KEY_RATE),
        event("c", "Турция расширила квоты на импорт", TURKEY),
    )

    summary = DraftAgent().write_summary(brief(Role.CFO, *events), RecordingProgress())

    assert summary["risks"] == [
        {
            "title": "Стоимость заёмных денег",
            "description": "2 события за период. Главное — «ЦБ повысил ставку».",
            "level": "high",
            "event_ids": ["a", "b"],
            "action": "Посчитать, как ставка скажется на платежах по кредитам и лизингу",
        }
    ]
    assert summary["opportunities"][0]["title"] == "Торговля: Турция"
    assert summary["events"][0]["why_it_matters"] == "Ключевая ставка ЦБ — есть кредит"
    assert summary["title"] == "Сеть магазинов одежды: 1 риск и 1 возможность"


def test_agent_reports_its_steps():
    progress = RecordingProgress()

    DraftAgent().write_summary(brief(Role.CEO, event("a", "Новость", KEY_RATE)), progress)

    assert [(step_id, status) for step_id, status, _ in progress.steps] == [
        ("impact", "running"),
        ("impact", "done"),
        ("findings", "running"),
        ("findings", "done"),
    ]


def summary_with_events(*titles: str) -> dict:
    return {
        "events": [
            {"id": f"evt_{i}", "title": title, "date": NOW.isoformat(), "article_ids": [f"art_{i}"]}
            for i, title in enumerate(titles)
        ]
    }


def test_answer_cites_matching_events_from_the_summary():
    summary = summary_with_events("Рубль укрепился к доллару", "Курс рубля и экспорт", "Налоги")
    lookup = FakeLookup([])

    reply = DraftAgent().answer(
        Question("Что с курсом рубля?", summary, ()), lookup, RecordingProgress()
    )

    assert "[art_0]" in reply["text"] and "[art_1]" in reply["text"]
    assert reply["article_ids"] == ["art_0", "art_1"]
    assert lookup.queries == []


def test_answer_searches_fresh_news_when_summary_has_nothing():
    fresh = event("fresh", "Минфин предложил новые льготы", KEY_RATE)
    lookup = FakeLookup([fresh])
    progress = RecordingProgress()

    reply = DraftAgent().answer(
        Question("Какие льготы обсуждают?", summary_with_events(), ()), lookup, progress
    )

    assert lookup.queries == ["льготы обсуждают"]
    assert "[art_fresh]" in reply["text"]
    assert ("search", "done", "Найдено 1 новость") in progress.steps


def test_unrelated_search_results_are_not_shown():
    lookup = FakeLookup([event("noise", "Смартфоны подорожали к праздникам", KEY_RATE)])

    reply = DraftAgent().answer(
        Question("Что с пошлинами на ткани?", summary_with_events(), ()),
        lookup,
        RecordingProgress(),
    )

    assert reply["article_ids"] == []


def test_question_about_a_risk_is_answered_with_that_risk():
    summary = {
        **summary_with_events("ЦБ повысил ставку", "Рубль укрепился"),
        "risks": [
            {
                "title": "Стоимость заёмных денег",
                "description": "1 событие за период.",
                "level": "medium",
                "event_ids": ["evt_0"],
                "action": "Посчитать платежи по кредитам",
            }
        ],
    }
    lookup = FakeLookup([])

    reply = DraftAgent().answer(
        Question("Подробнее про «Стоимость заёмных денег»", summary, ()),
        lookup,
        RecordingProgress(),
    )

    assert reply["text"].startswith("«Стоимость заёмных денег» — средний риск.")
    assert "Что сделать: посчитать платежи по кредитам." in reply["text"]
    assert reply["article_ids"] == ["art_0"]
    assert lookup.queries == []


def test_notes_that_differ_only_in_numbers_count_as_one_event():
    events = (
        event("d23", "ЦБ установил курс доллара на 23 октября на уровне 81,13", KEY_RATE, score=3),
        event("d22", "ЦБ установил курс доллара на 22 октября на уровне 81,97", KEY_RATE, score=2),
        event("rate", "Банки повысили ставки по вкладам", KEY_RATE, score=1),
    )

    summary = DraftAgent().write_summary(brief(Role.CFO, *events), RecordingProgress())

    assert [item["id"] for item in summary["events"]] == ["d23", "rate"]


def test_highlights_take_one_event_per_topic_risks_first():
    events = (
        event("a", "Рубль укрепился", KEY_RATE, score=5),
        event("b", "ЦБ повысил ставку", KEY_RATE, score=4),
        event("c", "Турция подняла пошлины", TURKEY, score=3),
    )

    summary = DraftAgent().write_summary(brief(Role.CEO, *events), RecordingProgress())

    assert [item["event_ids"] for item in summary["highlights"]] == [["b"], ["c"]]


def test_answer_admits_when_nothing_is_found():
    reply = DraftAgent().answer(
        Question("Что с медью?", summary_with_events(), ()), FakeLookup([]), RecordingProgress()
    )

    assert reply["text"].startswith("Ни в сводке, ни в свежих новостях")
    assert reply["article_ids"] == []

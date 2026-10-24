"""Контракт с агентом: что он получает на вход и что должен уметь.

Агент получает уже собранные данные — профиль, темы, события с текстами статей — и пишет
выводы. Свои шаги он сообщает через progress.step(...): их видит клиент. Чтобы подключить
настоящего агента вместо чернового, достаточно реализовать SummaryAgent и поменять одну
строку в container.py.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Protocol

from .progress import RunProgress


@dataclass(frozen=True)
class BriefTopic:
    id: str
    title: str
    kind: str
    weight: float
    reasons: tuple[str, ...]  # почему тема важна компании — словами для клиента


@dataclass(frozen=True)
class BriefArticle:
    id: str
    title: str
    publisher: str
    domain: str
    url: str
    published_at: datetime


@dataclass(frozen=True)
class BriefEvent:
    """Событие — заметки разных изданий об одном и том же. id — это cluster_id парсера."""

    id: str
    title: str
    lead: str
    text: str  # текст главной статьи, если его удалось скачать; иначе пусто
    published_at: datetime
    topic_ids: tuple[str, ...]  # первой идёт главная тема события
    score: float
    articles: tuple[BriefArticle, ...]

    @property
    def topic_id(self) -> str:
        """Главная тема события — та, по которой парсер нашёл больше всего его заметок.
        Она не зависит от компании: одно событие у всех относится к одной теме."""
        return self.topic_ids[0] if self.topic_ids else ""


class HasTopic(Protocol):
    @property
    def topic_id(self) -> str: ...


def topic_leaders_first[Event: HasTopic](events: Iterable[Event]) -> list[Event]:
    """Сначала главное событие каждой темы, потом остальные; внутри — прежний порядок.

    Так первые места не займут перепечатки одного решения ЦБ, и агент увидит все темы
    компании. Выбор зависит только от порядка важности, а не от того, какие тексты успели
    скачаться: одни и те же новости дают агенту один и тот же вход.
    """
    leaders, others, seen = [], [], set()
    for event in events:
        (others if event.topic_id in seen else leaders).append(event)
        seen.add(event.topic_id)
    return leaders + others


@dataclass(frozen=True)
class Brief:
    company_title: str
    industry: str
    region: str
    role: str
    role_title: str
    period_from: date
    period_to: date
    topics: tuple[BriefTopic, ...]
    events: tuple[BriefEvent, ...]
    company_id: str = ""

    def topic(self, topic_id: str) -> BriefTopic | None:
        return next((topic for topic in self.topics if topic.id == topic_id), None)


@dataclass(frozen=True)
class Question:
    text: str
    summary: dict  # готовая сводка, по которой задан вопрос
    history: tuple[tuple[str, str], ...]  # предыдущие реплики: (автор, текст)


class NewsLookup(Protocol):
    """Поиск свежих новостей по словам — инструмент агента для уточняющих вопросов."""

    def search(self, text: str) -> list[BriefEvent]: ...


class SummaryAgent(Protocol):
    """Шаги заранее не объявляются: агент сообщает о каждом через progress.step, когда за
    него берётся, и делает столько шагов, сколько нужно."""

    name: str

    def write_summary(self, brief: Brief, progress: RunProgress) -> dict:
        """Возвращает title, highlights, events, risks, opportunities, actions,
        suggested_questions и, если есть, overview — вступительный абзац. Ссылки — только
        на id событий и статей из брифа. Агент, который сам не справился и отдал сводку
        чернового, сообщает это полем generator."""

    def answer(self, question: Question, news: NewsLookup, progress: RunProgress) -> dict:
        """Возвращает {"text": ...}; ссылка на статью — прямо в тексте: [art_…]. Сервер
        пронумерует ссылки и соберёт по ним список источников."""

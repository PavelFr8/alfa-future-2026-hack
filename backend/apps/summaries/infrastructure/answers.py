"""Ответы ИИ на уточняющие вопросы по сводке.

Модель отвечает по материалам сводки. Если их не хватает, она просит свежий поиск, и тогда
отвечает ещё раз — уже с найденными новостями. Ссылаться можно только на статьи из этих
материалов: сервер пронумерует ссылки и выбросит выдуманные (checks.number_citations).
"""

import json
from pathlib import Path

from rest_framework import serializers

from agent.llm import AgentError
from agent.orchestrator import LLM
from agent.schemas.outputs import StrictSerializer, contract_schema

from ..application.brief import BriefEvent, NewsLookup, Question
from ..application.progress import RunProgress, StepStatus
from ..application.wording import agree, count, shorten
from .draft_agent import topic_words

PROMPTS = Path(__file__).with_name("prompts")
HISTORY = 6
NOTHING_FOUND = (
    "Ни в сводке, ни в свежих новостях ответа не нашлось. Попробуйте спросить иначе — "
    "например, назовите страну, товар или отрасль."
)


class Reply(StrictSerializer):
    answer = serializers.CharField(allow_blank=True, max_length=4000)
    search_query = serializers.CharField(allow_blank=True, max_length=120)


class AnswerWriter:
    def __init__(self, llm: LLM, progress: RunProgress) -> None:
        self.llm = llm
        self.progress = progress
        self.running: tuple[str, str] | None = None
        rules = (PROMPTS / "answer.v1.txt").read_text(encoding="utf-8")
        schema = "\nJSON Schema (обязательный контракт):\n" + json.dumps(
            contract_schema(Reply()), ensure_ascii=False
        )
        self.system = rules + schema
        # После поиска — те же правила плюс «ответь сейчас, больше не ищи».
        after_search = (PROMPTS / "answer_after_search.v1.txt").read_text(encoding="utf-8")
        self.system_after_search = rules + after_search + schema

    def answer(self, question: Question, news: NewsLookup) -> dict:
        try:
            return self._answer(question, news)
        except Exception:
            # Шаг, на котором всё сорвалось, не должен остаться «в работе».
            if self.running:
                step_id, title = self.running
                self.progress.step(step_id, StepStatus.WARNING, title, detail="Этап не удался")
            raise

    def _answer(self, question: Question, news: NewsLookup) -> dict:
        self._begin("lookup", "Ищу ответ в сводке")
        first = self._ask(materials(question, fresh=[]), searched=False)
        if first["answer"] and not first["search_query"]:
            self._end("lookup", StepStatus.DONE, "Ответ есть в сводке")
            return {"text": first["answer"]}
        self._end("lookup", StepStatus.DONE, "В сводке прямого ответа нет")

        query = first["search_query"] or topic_words(question.text) or question.text
        self.progress.check_cancelled()
        self._begin("search", f"Ищу свежие новости: «{shorten(query, 60)}»")
        fresh = news.search(query)
        if fresh:
            found = count(len(fresh), "новость", "новости", "новостей")
            self._end(
                "search", StepStatus.DONE, f"{agree(len(fresh), 'Найдена', 'Найдено')} {found}"
            )
        else:
            self._end("search", StepStatus.WARNING, "Свежих новостей не нашлось")

        self.progress.check_cancelled()
        self._begin("compose", "Формулирую ответ")
        second = self._ask(materials(question, fresh=fresh), searched=True)
        self._end("compose", StepStatus.DONE, "Ответ готов")
        return {"text": second["answer"] or first["answer"] or NOTHING_FOUND}

    def _begin(self, step_id: str, title: str) -> None:
        self.running = (step_id, title)
        self.progress.step(step_id, StepStatus.RUNNING, title)

    def _end(self, step_id: str, status: StepStatus, title: str) -> None:
        self.running = None
        self.progress.step(step_id, status, title)

    def _ask(self, payload: dict, searched: bool) -> dict:
        system = self.system_after_search if searched else self.system
        form = Reply(data=self.llm.complete(system, payload).data)
        if not form.is_valid():
            raise AgentError("Ответ модели на вопрос не соответствует контракту.")
        reply = form.validated_data
        # После поиска пустой ответ законен — «не нашлось»; до поиска это ошибка модели.
        if not searched and not reply["answer"] and not reply["search_query"]:
            raise AgentError("Модель не ответила и не попросила поиск.")
        return reply


def materials(question: Question, fresh: list[BriefEvent]) -> dict:
    """Всё, на что модели можно опираться. id новостей — id статей: на них и ссылки."""
    summary = question.summary
    main_article = {event["id"]: event["article_ids"][0] for event in summary.get("events", [])}

    def sources(item: dict) -> list[str]:
        return [main_article[i] for i in item.get("event_ids", []) if i in main_article]

    def finding(item: dict) -> dict:
        return {
            "title": item["title"],
            "description": item["description"],
            "action": item.get("action", ""),
            "sources": sources(item),
        }

    summary_news = [
        {
            "id": event["article_ids"][0],
            "title": event["title"],
            "date": event["date"][:10],
            "lead": event.get("summary", ""),
            "why_it_matters": event.get("why_it_matters", ""),
        }
        for event in summary.get("events", [])
    ]
    fresh_news = [
        {
            "id": event.articles[0].id,
            "title": event.title,
            "date": event.published_at.date().isoformat(),
            "lead": event.lead,
            "publisher": event.articles[0].publisher,
        }
        for event in fresh
    ]
    return {
        "question": question.text,
        "history": [
            {"author": author, "text": text} for author, text in question.history[-HISTORY:]
        ],
        "company": summary.get("company", {}),
        "audience": summary.get("audience", {}),
        "summary": {
            "overview": summary.get("overview", ""),
            "highlights": [
                {"text": item["text"], "sources": sources(item)}
                for item in summary.get("highlights", [])
            ],
            "risks": [finding(item) for item in summary.get("risks", [])],
            "opportunities": [finding(item) for item in summary.get("opportunities", [])],
            "actions": [item["title"] for item in summary.get("actions", [])],
        },
        "news": summary_news + fresh_news,
    }

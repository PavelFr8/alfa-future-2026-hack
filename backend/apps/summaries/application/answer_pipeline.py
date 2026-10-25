"""Ответ на уточняющий вопрос по сводке."""

from apps.news.application.search import SearchQuery
from apps.news.container import NewsParser

from ..models import Message, Run
from .brief import BriefArticle, BriefEvent, Question, SummaryAgent
from .checks import number_citations
from .progress import RunProgress
from .summary_pipeline import source_payload

HISTORY_LIMIT = 10
LOOKUP_LIMIT = 5
# Клиент видит шаг «Ищу свежие новости» и готов подождать. За обычные 8 секунд новая тема
# не всегда успевает загрузиться, и ответ говорил бы «свежих новостей не нашлось».
LOOKUP_WAIT_SECONDS = 25


def message_payload(message: Message) -> dict:
    return {
        "id": str(message.pk),
        "author": message.author,
        "text": message.text,
        "sources": message.sources,
        "run_id": message.run_id,
        "created_at": message.created_at.isoformat(),
    }


class ParserLookup:
    """Поиск свежих новостей через парсер — для вопросов, на которые в сводке ответа нет.

    Запоминает найденные статьи: ответ сможет на них сослаться.
    """

    def __init__(self, parser: NewsParser, caller: str) -> None:
        self._parser = parser
        self._caller = caller
        self.found: dict[str, BriefArticle] = {}

    def search(self, text: str) -> list[BriefEvent]:
        query = SearchQuery(
            keywords=(text,),
            limit=LOOKUP_LIMIT,
            caller=self._caller,
            wait_seconds=LOOKUP_WAIT_SECONDS,
        )
        events = []
        for story in self._parser.search.search(query).articles:
            article = BriefArticle(
                id=story.id,
                title=story.title,
                publisher=story.source.name,
                domain=story.source.domain,
                url=story.url or story.source_link,
                published_at=story.published_at,
            )
            self.found[article.id] = article
            events.append(
                BriefEvent(
                    id=story.cluster_id,
                    title=story.title,
                    lead=story.lead,
                    text="",
                    published_at=story.published_at,
                    topic_ids=story.topic_ids,
                    score=story.score,
                    articles=(article,),
                )
            )
        return events


class AnswerPipeline:
    def __init__(self, *, parser: NewsParser, agent: SummaryAgent) -> None:
        self._parser = parser
        self._agent = agent

    def run(self, run: Run, progress: RunProgress) -> dict:
        summary = run.summary
        question = run.messages.get(author=Message.Author.USER)
        earlier = summary.messages.filter(pk__lt=question.pk).order_by("-pk")[:HISTORY_LIMIT]
        history = tuple((message.author, message.text) for message in reversed(earlier))
        lookup = ParserLookup(self._parser, caller=f"question:{run.user.get_username()}")

        reply = self._agent.answer(
            Question(text=question.text, summary=summary.result, history=history),
            lookup,
            progress,
        )

        known = {source["id"]: source for source in summary.result.get("sources", [])}
        known |= {
            source["source_id"]: {
                "id": source["source_id"],
                "title": source["title"],
                "publisher": source.get("source_name", "Альфа-Банк"),
                "url": source.get("url"),
                "published_at": source.get("published_at") or source.get("available_at"),
                "date_label": source.get("date_label"),
            }
            for source in summary.result.get("expert_analysis", {}).get("bank_sources", [])
        }
        known |= {article_id: source_payload(a) for article_id, a in lookup.found.items()}
        text, sources = number_citations(reply["text"], known)
        answer = Message.objects.create(
            summary=summary,
            run=run,
            author=Message.Author.ASSISTANT,
            text=text.strip(),
            sources=sources,
        )
        return {"message": message_payload(answer)}

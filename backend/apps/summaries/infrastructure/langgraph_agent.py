"""ИИ-агент сводок: граф агентов из backend/agent (LangGraph) за протоколом SummaryAgent.

Граф планирует анализ, выделяет новостные факты с дословными цитатами, оценивает влияние
на компанию, предлагает действия, проверяет всё это отдельным агентом-ревьюером и пишет
вступление. Каждый его этап клиент видит шагом в цепочке.

Новости граф не ищет сам, а берёт из брифа: их уже нашёл и прочитал конвейер сводки, и клиент
видел этот поиск по шагам. Если шлюз LLM недоступен или подтверждённых фактов не нашлось,
сводку пишет черновой агент, и фронт помечает её как черновую.

На уточняющие вопросы отвечает та же модель (answers.py), при сбое — тоже черновой агент.
"""

import logging
from collections.abc import Callable, Iterable
from datetime import UTC

from agent.container import analysis_runner
from agent.llm import AgentError
from agent.orchestrator import Orchestrator
from agent.tools.company_news import CompanyNewsTools, ResearchContext

from ..application.brief import Brief, BriefEvent, NewsLookup, Question
from ..application.progress import RunCancelled, RunProgress, StepStatus
from ..application.wording import agree, count, lower_first, shorten
from .answers import AnswerWriter
from .draft_agent import (
    DraftAgent,
    describe_event,
    suggested_questions,
    summary_title,
    theme_of,
    top_events,
)

logger = logging.getLogger(__name__)

# Граф читает несколько самых важных для роли событий, и не целиком: так запросы к модели
# остаются в бюджете токенов шлюза (LLM_MAX_TOTAL_TOKENS).
EVENTS_FOR_GRAPH = 5
TEXT_CHARS = 1200
HIGHLIGHTS = 3
WHY_CHARS = 300
KINDS = {"risk": "Риск", "opportunity": "Возможность", "neutral": "Фон"}


class LangGraphAgent:
    name = "langgraph"

    def write_summary(self, brief: Brief, progress: RunProgress) -> dict:
        if not brief.events:
            return self._draft(brief, progress, "ИИ-агенту нечего анализировать: новостей нет")
        try:
            with analysis_runner() as configured:
                graph = ReportedGraph(configured, BriefNews(brief), progress)
                report = graph.run(brief.company_id, limit=EVENTS_FOR_GRAPH)
            if report["facts"]:
                return summary_from_report(report, brief)
            # Почему фактов нет, граф объясняет в ограничениях отчёта — оператору это нужно видеть.
            logger.warning(
                "ИИ-агент не нашёл подтверждённых фактов для %s: %s",
                brief.company_id,
                "; ".join(report["limitations"][-3:]),
            )
            reason = "ИИ-агент не нашёл подтверждённых фактов"
        except RunCancelled:
            raise
        except AgentError as error:
            # Шлюз недоступен или модель нарушила контракт — сбой внешней системы, а не наш:
            # трассировка тут ничего не добавит.
            logger.warning("ИИ-агент не подготовил сводку: %s", error)
            reason = "ИИ-агент сейчас недоступен"
        except Exception:
            # Что бы ни случилось с графом, клиент получит сводку.
            logger.exception("ИИ-агент не подготовил сводку")
            reason = "ИИ-агент сейчас недоступен"
        return self._draft(brief, progress, reason)

    def answer(self, question: Question, news: NewsLookup, progress: RunProgress) -> dict:
        try:
            with analysis_runner() as configured:
                return AnswerWriter(configured.llm, progress).answer(question, news)
        except RunCancelled:
            raise
        except AgentError as error:
            logger.warning("ИИ-агент не ответил на вопрос: %s", error)
        except Exception:
            # Как и со сводкой: без ответа клиент не останется.
            logger.exception("ИИ-агент не ответил на вопрос")
        progress.step(
            "agent",
            StepStatus.WARNING,
            "ИИ-агент сейчас недоступен",
            detail="Отвечает черновой агент",
        )
        return DraftAgent().answer(question, news, progress)

    def _draft(self, brief: Brief, progress: RunProgress, reason: str) -> dict:
        progress.step("agent", StepStatus.WARNING, reason, detail="Сводку пишет черновой агент")
        return {**DraftAgent().write_summary(brief, progress), "generator": DraftAgent.name}


class BriefNews:
    """Инструменты графа: профиль компании — из базы, новости — уже найденные в брифе."""

    def __init__(self, brief: Brief) -> None:
        self.brief = brief

    def company(self, company_id: str) -> dict:
        return CompanyNewsTools().company(company_id)

    def collect(self, company: dict, limit: int, keywords: list[str]) -> ResearchContext:
        # Дополнительные запросы планировщика не ищем: сводка может ссылаться только
        # на события брифа, а их поиск клиент уже видел.
        sources = [as_source(event) for event in events_for_graph(self.brief, limit)]
        return ResearchContext(company, sources, list(company.get("limitations", [])))


def events_for_graph(brief: Brief, limit: int) -> list[BriefEvent]:
    """Самые важные события, но сначала по одному на тему: иначе все места займут перепечатки
    одного решения ЦБ, и агент не увидит остальных тем компании. Внутри — сначала события
    с прочитанной статьёй: по одному заголовку исследователю не на что сослаться."""
    ranked = top_events(brief, limit=len(brief.events))
    by_topic: dict[str, list[BriefEvent]] = {}
    for event in ranked:
        by_topic.setdefault(main_topic(event, brief), []).append(event)
    leaders = [read_first(events)[0] for events in by_topic.values()]
    others = [event for event in ranked if event not in leaders]
    return (read_first(leaders) + read_first(others))[:limit]


def read_first(events: list[BriefEvent]) -> list[BriefEvent]:
    # sorted устойчив: внутри «прочитанных» и «непрочитанных» порядок по важности сохраняется.
    return sorted(events, key=lambda event: not event.text)


def main_topic(event: BriefEvent, brief: Brief) -> str:
    topics = [topic for topic in map(brief.topic, event.topic_ids) if topic]
    return max(topics, key=lambda topic: topic.weight).id if topics else event.id


def as_source(event: BriefEvent) -> dict:
    """Событие брифа как источник графа. Его id — id главной статьи события."""
    article = event.articles[0]
    text = event.text or event.lead
    return {
        "source_id": article.id,
        "source_type": "external_news",
        "title": event.title,
        "text": text[:TEXT_CHARS],
        "text_truncated": len(text) > TEXT_CHARS,
        "url": article.url,
        "source_name": article.publisher,
        # Граф сверяет дату статьи с датой анализа в UTC.
        "published_at": event.published_at.astimezone(UTC).isoformat(),
    }


class ReportedGraph(Orchestrator):
    """Граф из backend/agent как есть, только каждый этап клиент видит шагом в цепочке."""

    def __init__(self, configured: Orchestrator, news: BriefNews, progress: RunProgress) -> None:
        # Шлюз и лимиты берём у оркестратора из analysis_runner(): настройки LLM_* проверяет
        # и соединение закрывает код backend/agent, а здесь меняются только новости и шаги.
        self.progress = progress
        super().__init__(
            configured.llm,
            news,
            max_total_tokens=configured.max_total_tokens,
            max_schema_repairs=configured.max_schema_repairs,
            partial_on_model_error=True,
            publish_report=True,
        )

    def _planner(self, state):
        return self._stage(state, "plan", "Составляю план анализа", super()._planner, planned)

    def _researcher(self, state):
        title = "Выделяю факты с дословными цитатами"
        return self._stage(state, "facts", title, super()._researcher, researched, repeats=True)

    def _analyst(self, state):
        title = "Оцениваю влияние на компанию"
        return self._stage(state, "impact", title, super()._analyst, analysed, repeats=True)

    def _advisor(self, state):
        title = "Подбираю действия"
        return self._stage(state, "advice", title, super()._advisor, advised, repeats=True)

    def _reviewer(self, state):
        title = "Агент-ревьюер проверяет выводы"
        return self._stage(state, "review", title, super()._reviewer, reviewed, repeats=True)

    def _report_writer(self, state):
        title = "Пишу вступление к сводке"
        return self._stage(state, "report", title, super()._report_writer, written)

    def _report_checker(self, state):
        title = "Редактор проверяет вступление"
        return self._stage(state, "report_check", title, super()._report_checker, edited)

    def _stage(
        self,
        state: dict,
        step_id: str,
        title: str,
        node: Callable[[dict], dict],
        describe: Callable[[dict], dict],
        repeats: bool = False,
    ) -> dict:
        # После замечаний ревьюера граф ещё раз проходит этапы проверки: это новые шаги.
        if repeats and state.get("attempt"):
            step_id, title = f"{step_id}-2", f"Повторно: {lower_first(title)}"
        self.progress.check_cancelled()
        self.progress.step(step_id, StepStatus.RUNNING, title)
        try:
            update = node(state)
            self.progress.step(step_id, **describe(update))
        except Exception as error:
            # Клиенту хватит «не удался», а причину — бюджет, схема ответа, шлюз — видит оператор.
            logger.warning("Этап графа %s не удался: %s", step_id, error)
            self.progress.step(step_id, StepStatus.WARNING, title, detail="Этап не удался")
            raise
        return update


def planned(update: dict) -> dict:
    focus = shorten(update["plan"]["focus"], 200)
    return {"status": StepStatus.DONE, "title": "План анализа готов", "detail": focus}


def researched(update: dict) -> dict:
    facts = update["facts"]
    if not facts:
        return {"status": StepStatus.WARNING, "title": "Подтверждённых фактов не нашлось"}
    return {
        "status": StepStatus.DONE,
        "title": f"{agree(len(facts), 'Выделен', 'Выделено')} "
        f"{count(len(facts), 'факт', 'факта', 'фактов')}",
        "detail": "У каждого — дословная цитата из статьи",
        "items": [{"label": shorten(fact["statement"], 200)} for fact in facts],
        "items_title": "Все факты",
    }


def analysed(update: dict) -> dict:
    findings = update["findings"]
    if not findings:
        return {"status": StepStatus.WARNING, "title": "Влияния на компанию не видно"}
    kinds = [finding["kind"] for finding in findings]
    return {
        "status": StepStatus.DONE,
        "title": f"{count(kinds.count('risk'), 'риск', 'риска', 'рисков')} и "
        f"{count(kinds.count('opportunity'), 'возможность', 'возможности', 'возможностей')}",
        "detail": "Каждый вывод связан с данными компании",
        "items": [
            {"label": KINDS[finding["kind"]], "detail": shorten(finding["explanation"], 200)}
            for finding in findings
        ],
        "items_title": "Все выводы",
    }


def advised(update: dict) -> dict:
    actions = update["recommendations"]
    return {
        "status": StepStatus.DONE,
        "title": f"Предложено {count(len(actions), 'действие', 'действия', 'действий')}",
        "items": [{"label": action["action"], "detail": action["rationale"]} for action in actions],
        "items_title": "Все действия",
    }


def reviewed(update: dict) -> dict:
    if update.get("retry"):
        issues = update["payload"]["review"]["issues"]
        return {
            "status": StepStatus.WARNING,
            "title": "Ревьюер вернул выводы на доработку",
            "detail": count(len(issues), "замечание", "замечания", "замечаний") if issues else "",
            "items": [{"label": shorten(issue, 200)} for issue in issues],
            "items_title": "Все замечания",
        }
    approved = ", ".join(
        [
            count(len(update["facts"]), "факт", "факта", "фактов"),
            count(len(update["findings"]), "вывод", "вывода", "выводов"),
            count(len(update["recommendations"]), "действие", "действия", "действий"),
        ]
    )
    return {"status": StepStatus.DONE, "title": "Ревьюер проверил выводы", "detail": approved}


def written(update: dict) -> dict:
    return {"status": StepStatus.DONE, "title": "Вступление написано"}


def edited(update: dict) -> dict:
    if "summary" in update["editorial_review"]["approved_sections"]:
        return {"status": StepStatus.DONE, "title": "Вступление одобрено"}
    return {
        "status": StepStatus.WARNING,
        "title": "Вступление не прошло проверку",
        "detail": "В сводку оно не попадёт",
    }


class ReportLinks:
    """Связи отчёта графа с событиями брифа. Источник графа — главная статья события, поэтому
    факт ведёт к событиям, вывод — к событиям своих фактов, действие — своих выводов."""

    def __init__(self, report: dict, brief: Brief) -> None:
        by_article = {event.articles[0].id: event for event in brief.events if event.articles}
        self.fact_events = {
            fact["id"]: unique(
                by_article[evidence["source_id"]]
                for evidence in fact["evidence"]
                if evidence["source_id"] in by_article
            )
            for fact in report["facts"]
        }
        self.finding_events = {
            finding["id"]: collect(self.fact_events, finding["fact_ids"])
            for finding in report["findings"]
        }
        # Клиент увидит первый вывод о каждом факте и первое действие по каждому выводу.
        self.fact_finding: dict[str, dict] = {}
        self.finding_action: dict[str, str] = {}
        for finding in report["findings"]:
            for fact_id in finding["fact_ids"]:
                self.fact_finding.setdefault(fact_id, finding)
        for item in report["recommendations"]:
            for finding_id in item["finding_ids"]:
                self.finding_action.setdefault(finding_id, item["action"])


def summary_from_report(report: dict, brief: Brief) -> dict:
    """Отчёт графа → сводка: факты — «Главное», выводы — риски и возможности, рекомендации —
    «Что сделать», одобренное редактором резюме — вступление."""
    links = ReportLinks(report, brief)
    risks = finding_cards(report, "risk", links, brief)
    opportunities = finding_cards(report, "opportunity", links, brief)
    return {
        "title": summary_title(brief, risks, opportunities),
        "overview": approved_overview(report),
        "highlights": [
            {
                "text": fact["statement"],
                "impact": impact(links.fact_finding.get(fact["id"])),
                "event_ids": ids(links.fact_events[fact["id"]]),
            }
            for fact in report["facts"][:HIGHLIGHTS]
        ],
        "events": key_events(report, links, brief),
        "risks": risks,
        "opportunities": opportunities,
        "actions": [
            {
                "title": item["action"],
                "event_ids": ids(collect(links.finding_events, item["finding_ids"])),
            }
            for item in report["recommendations"]
        ],
        "suggested_questions": suggested_questions(brief, risks),
    }


def finding_cards(report: dict, kind: str, links: ReportLinks, brief: Brief) -> list[dict]:
    return [
        {
            "title": finding_title(finding, links.finding_events[finding["id"]], brief),
            "description": finding["explanation"],
            "event_ids": ids(links.finding_events[finding["id"]]),
            "action": links.finding_action.get(finding["id"], ""),
        }
        for finding in report["findings"]
        if finding["kind"] == kind
    ]


def key_events(report: dict, links: ReportLinks, brief: Brief) -> list[dict]:
    """События, на которых стоят факты, в порядке фактов — каждое по одному разу."""
    cards: dict[str, dict] = {}
    for fact in report["facts"]:
        for event in links.fact_events[fact["id"]]:
            if event.id not in cards:
                cards[event.id] = event_card(event, links.fact_finding.get(fact["id"]), brief)
    return list(cards.values())


def collect(events_by_id: dict[str, list[BriefEvent]], item_ids: list[str]) -> list[BriefEvent]:
    """События нескольких фактов или выводов, без повторов."""
    return unique(event for item_id in item_ids for event in events_by_id.get(item_id, []))


def ids(events: list[BriefEvent]) -> list[str]:
    return [event.id for event in events]


def unique(events: Iterable[BriefEvent]) -> list[BriefEvent]:
    return list(dict.fromkeys(events))


def impact(finding: dict | None) -> str:
    return finding["kind"] if finding else "neutral"


def finding_title(finding: dict, events: list[BriefEvent], brief: Brief) -> str:
    """Заголовок вывода — тема его событий, как у чернового агента: «Стоимость заёмных денег»."""
    topics = [topic for event in events for topic in map(brief.topic, event.topic_ids) if topic]
    if topics:
        return theme_of(max(topics, key=lambda topic: topic.weight))
    return shorten(finding["explanation"], 80)


def event_card(event: BriefEvent, finding: dict | None, brief: Brief) -> dict:
    card = {**describe_event(event, brief), "impact": impact(finding)}
    if finding:
        card["why_it_matters"] = shorten(finding["explanation"], WHY_CHARS)
    return card


def approved_overview(report: dict) -> str:
    """Вступление — только одобренное редактором графа: неодобренное граф заменяет шаблоном."""
    final = report.get("final_report", {})
    approved = {
        check["section"] for check in final.get("editorial_checks", []) if check["approved"]
    }
    return final["narrative"]["summary"]["text"] if "summary" in approved else ""

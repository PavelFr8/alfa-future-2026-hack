"""Adapter from the verified expert engine to the summaries UI, without rewriting cards."""

from copy import deepcopy

from agent.bank_search.service import retrieve_bank_context
from agent.container import analysis_runner
from agent.llm import AgentError
from agent.reporting import check_sources, expert_document_sections, publish
from agent.tools.company_news import CompanyNewsTools, ResearchContext, select_excerpt

from ..application.offers import pick_offers
from ..application.progress import StepFailed, StepStatus


class BriefTools(CompanyNewsTools):
    def __init__(self, brief):
        self.brief = brief

    def company(self, company_id):
        company = super().company(company_id)
        company["audience"] = {"role": self.brief.role, "title": self.brief.role_title}
        return company

    def collect(self, company, limit, keywords):
        sources, limitations = [], list(company.get("limitations", []))
        for event in self.brief.events[:limit]:
            if not event.articles:
                continue
            article = event.articles[0]
            text = event.text or event.lead
            sources.append(
                {
                    "source_id": article.id,
                    "article_id": article.id,
                    "source_type": "external_news",
                    "cluster_id": event.id,
                    "title": event.title,
                    "text": select_excerpt(text, keywords),
                    "text_truncated": len(text) > 8000,
                    "url": article.url,
                    "source_link": article.url,
                    "source_name": article.publisher,
                    "published_at": event.published_at.isoformat(),
                    "matched_by": list(event.topic_ids),
                }
            )
            if not event.text:
                limitations.append(f"Статья {article.id}: доступен только заголовок и анонс.")
        bank = retrieve_bank_context(company, sources)
        return ResearchContext(
            company, sources, limitations + bank.limitations, bank.sources, bank.diagnostics
        )


class ExpertAgent:
    name = "expert"

    def write_summary(self, brief, progress):
        progress.check_cancelled()
        try:
            with analysis_runner() as runner:
                if not runner.expert_pipeline:
                    raise AgentError("Для сводок задайте LLM_PIPELINE=expert.")
                runner.require_client_takeaway = True
                runner.tools = BriefTools(brief)
                runner.publish_report = False
                stages = AgentStages(progress)
                runner.stage_callback = stages
                for client in (runner.llm, runner.review_llm, runner.strategy_llm):
                    client.before_request = stages.heartbeat
                report = runner.run(brief.company_id, limit=min(20, max(1, len(brief.events))))
        except AgentError as error:
            raise StepFailed("expert", str(error)) from None
        progress.check_cancelled()
        if not check_sources(report)["all_supported"]:
            raise StepFailed("expert", "Анализ не прошёл проверку доказательств.")
        progress.step(
            "expert",
            StepStatus.DONE,
            "Проверенная часть анализа готова"
            if report.get("status") == "partial"
            else "Экспертный анализ проверен",
        )
        return summary_payload(publish(report), brief)

    def answer(self, question, news, progress):
        from .followup import answer_question

        try:
            with analysis_runner() as runner:
                return answer_question(runner, question, progress)
        except AgentError as error:
            raise StepFailed("answer", str(error)) from None


def summary_payload(report, brief):
    """Map references and copy text; retain the complete checked analysis for audit/UI."""
    source_events = {a.id: e.id for e in brief.events for a in e.articles}
    facts = {f["id"]: f for f in report["facts"]}

    def event_ids(card):
        return list(
            dict.fromkeys(
                source_events[e["source_id"]]
                for fid in card["fact_ids"]
                for e in facts[fid]["evidence"]
                if e["source_id"] in source_events
            )
        )

    experts = report.get("expert_cards", [])
    events = []
    for event in brief.events:
        linked = [c for c in experts if event.id in event_ids(c)]
        if not linked:
            continue
        ids = list(
            dict.fromkeys(
                e["source_id"]
                for c in linked
                for fid in c["fact_ids"]
                for e in facts[fid]["evidence"]
                if source_events.get(e["source_id"]) == event.id
            )
        )
        statements = list(
            dict.fromkeys(facts[fid]["statement"] for c in linked for fid in c["fact_ids"])
        )
        events.append(
            {
                "id": event.id,
                "title": event.title,
                "date": event.published_at.isoformat(),
                "summary": " ".join(statements),
                "topic": None,
                "impact": linked[0]["kind"],
                "why_it_matters": "\n\n".join(c["explanation"] for c in linked),
                "article_ids": ids,
            }
        )
    strategies = report.get("strategy_cards", [])

    def finding(card):
        draft = card["grounding"]["draft"]
        return {
            "id": card["id"],
            "title": draft["decision"],
            "description": card["explanation"],
            "action": draft["verification"],
            "event_ids": event_ids(card),
        }

    return {
        "title": f"{brief.company_title}: экспертный анализ",
        "events": events,
        "highlights": [],
        "risks": [finding(c) for c in strategies if c["kind"] == "risk"],
        "opportunities": [finding(c) for c in strategies if c["kind"] == "opportunity"],
        "actions": [
            {"title": c["grounding"]["draft"]["verification"], "event_ids": event_ids(c)}
            for c in strategies
        ],
        "suggested_questions": [],
        "expert_analysis": deepcopy(report),
        "expert_sections": expert_document_sections(report),
        "offers": pick_offers(report),
    }


class AgentStages:
    """Separate persisted rows for every agent invocation and review round."""

    TITLES = {
        "bank_search": "Подбираю аналитику банка к новостям",
        "revision": "Ревьюер вернул анализ на доработку",
        "planner": "Определяю фокус анализа",
        "researcher": "Проверяю факты новостей",
        "news_expert": "Разбираю влияние события на компанию",
        "reasoner": "Анализирую профиль компании",
        "reasoned_reviewer": "Ревьюер проверяет экспертные выводы",
        "strategist": "Формирую инсайты и возможности",
        "strategy_reviewer": "Ревьюер проверяет стратегические выводы",
    }

    def __init__(self, progress):
        self.progress = progress
        self.current = None
        self.seen = set()
        self.labels = {}

    def __call__(self, event):
        self.progress.check_cancelled()
        role, identifier = event["role"], event["id"]
        if identifier not in self.labels:
            key = (role, tuple(event.get("card_ids", [])))
            title = self.TITLES.get(role, "Проверяю анализ")
            if key in self.seen:
                title = "Повторный этап: " + title.lower()
            self.labels[identifier] = title
            self.seen.add(key)
        detail = event.get("detail", "")
        if event.get("card_ids"):
            detail = f"Выводов в этой группе: {len(event['card_ids'])}."
        if event.get("rejected_ids"):
            detail = f"Возвращено на доработку: {len(event['rejected_ids'])}."
        status = StepStatus(event["status"])
        if status is StepStatus.WARNING and not event.get("detail"):
            detail = "Этап не завершён. Непроверенные выводы не будут опубликованы."
        self.current = (identifier, status, self.labels[identifier], detail)
        self.progress.step(*self.current)

    def heartbeat(self):
        self.progress.check_cancelled()
        if self.current and self.current[1] is StepStatus.RUNNING:
            self.progress.step(*self.current)

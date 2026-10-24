"""Инструменты чтения: профиль и новости через уже существующие сервисы."""

from dataclasses import dataclass, field

from agent.bank_materials import load_bank_materials
from agent.llm import AgentError
from apps.datasets.context import get_company_context
from apps.news.application.search import SearchQuery
from apps.news.container import get_parser
from apps.news.models import Article

MAX_ARTICLE_CHARS = 8000


class CompanyUnavailable(AgentError):
    """No reliable company profile exists; publication may explain missing data."""


@dataclass(frozen=True)
class ResearchContext:
    company: dict
    sources: list[dict]
    limitations: list[str]
    bank_sources: list[dict] = field(default_factory=list)


class CompanyNewsTools:
    def company(self, company_id: str) -> dict:
        try:
            return get_company_context(company_id)
        except ValueError as error:
            raise CompanyUnavailable(str(error)) from None

    def collect(self, company: dict, limit: int, keywords: list[str]) -> ResearchContext:
        result = get_parser().search.search(
            SearchQuery(
                company_id=company["id"],
                keywords=tuple(keywords),
                limit=limit,
                include_text=True,
                caller="agent",
            )
        )
        # Перечитываем готовые тексты: сам анализ не скачивает страницы и не ждёт worker.
        stored = Article.objects.in_bulk([item.id for item in result.articles])
        sources, limitations = [], list(company.get("limitations", []))
        if result.partial:
            limitations.append("Поиск неполный: часть тем загружается или недоступна.")
        for item in result.articles:
            article = stored.get(item.id)
            text = article.text if article else item.text
            if not text:
                limitations.append(f"Статья {item.id}: доступен только заголовок.")
            sources.append(
                {
                    "source_id": item.id,
                    "article_id": item.id,
                    "source_type": "external_news",
                    "cluster_id": item.cluster_id,
                    "title": item.title,
                    "text": select_excerpt(text or "", keywords + [company.get("okved_name", "")]),
                    "text_truncated": len(text or "") > MAX_ARTICLE_CHARS,
                    "url": (article.url if article else "") or item.url or item.source_link,
                    "source_link": item.source_link,
                    "source_name": item.source.name,
                    "published_at": item.published_at.isoformat(),
                    "matched_by": list(item.matched_by),
                }
            )
        bank_sources = load_bank_materials(company=company, keywords=keywords)
        if not bank_sources:
            limitations.append("Материалы банка для даты анализа недоступны.")
        if not sources:
            limitations.append(
                "Новости по компании не найдены; анализ ограничен доступным профилем."
            )
        return ResearchContext(company, sources, limitations, bank_sources)


def select_excerpt(text, queries):
    if len(text) <= MAX_ARTICLE_CHARS:
        return text
    # Сохраняем непрерывный фрагмент вокруг совпадения: цитата проверяется дословно.
    words = [w.casefold() for query in queries for w in query.split() if len(w) >= 4]
    lowered = text.casefold()
    positions = [lowered.find(w) for w in words if lowered.find(w) >= 0]
    start = max(0, min(positions) - 500) if positions else 0
    return text[start : start + MAX_ARTICLE_CHARS]

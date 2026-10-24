from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from agent.llm import AgentError
from agent.tools.company_news import CompanyNewsTools
from apps.companies.models import Company
from apps.news.domain.articles import EnrichStatus
from apps.news.models import Article


@pytest.mark.django_db
def test_tools_use_existing_profile_and_ready_text(monkeypatch):
    Company.objects.create(id="U_1", okved_name="Производство")
    now = datetime.now(UTC)
    article = Article.objects.create(
        id="a1",
        source_link="https://example.org/rss",
        url="https://example.org/article",
        title="Новость",
        text="Готовый текст статьи",
        published_at=now,
        fetched_at=now,
        cluster_id="c1",
        enrich_status=EnrichStatus.DONE,
    )
    queries = []

    def search(query):
        queries.append(query)
        return SimpleNamespace(
            partial=True,
            articles=[
                SimpleNamespace(
                    id=article.id,
                    text=None,
                    title=article.title,
                    cluster_id="c1",
                    url=None,
                    source_link=article.source_link,
                    source=SimpleNamespace(name="Источник"),
                    published_at=now,
                    matched_by=("has_credit",),
                )
            ],
        )

    monkeypatch.setattr(
        "agent.tools.company_news.get_parser",
        lambda: SimpleNamespace(search=SimpleNamespace(search=search)),
    )
    tools = CompanyNewsTools()
    context = tools.collect(tools.company("U_1"), 5, ["ключевая ставка"])
    assert context.company["okved_name"] == "Производство"
    assert context.sources[0]["text"] == article.text
    assert context.sources[0]["url"] == article.url
    assert "Поиск неполный: часть тем загружается или недоступна." in context.limitations
    assert queries[0].caller == "agent"
    assert queries[0].keywords == ("ключевая ставка",)
    assert queries[0].limit == 5


@pytest.mark.django_db
def test_unknown_company_fails_before_news_search():
    with pytest.raises(AgentError, match="не найдена"):
        CompanyNewsTools().company("unknown")

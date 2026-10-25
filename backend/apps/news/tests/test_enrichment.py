import pytest

from apps.news.application.ports import FetchedArticle, FetchError
from apps.news.domain.articles import EnrichStatus
from apps.news.models import Article

from .fakes import NOW

pytestmark = pytest.mark.django_db

LINK = "https://www.interfax.ru/business/1"


def make_article(article_id: str = "art_1", priority: int = 1, link: str = LINK) -> Article:
    return Article.objects.create(
        id=article_id,
        source_link=link,
        title="ЦБ сохранил ключевую ставку 14%",
        published_at=NOW,
        fetched_at=NOW,
        cluster_id="evt_1",
        enrich_priority=priority,
    )


def test_enrichment_saves_original_link_text_and_lead(news, fetcher):
    article = make_article()
    fetcher.pages[LINK] = FetchedArticle("https://www.interfax.ru/1", "Первый абзац.\nВторой.")

    processed = news.enricher.enrich_pending(batch_size=5)

    article.refresh_from_db()
    assert processed == 1
    assert article.url == "https://www.interfax.ru/1"
    assert article.text == "Первый абзац.\nВторой."
    assert article.lead == "Первый абзац."
    assert article.enrich_status == EnrichStatus.DONE
    assert article.enriched_at == NOW


def test_lead_from_search_results_is_kept_when_the_text_arrives(news, fetcher):
    article = make_article()
    Article.objects.filter(pk=article.pk).update(lead="Банк России сохранил ставку 14%.")
    fetcher.pages[LINK] = FetchedArticle("https://www.interfax.ru/1", ".\nТекст статьи.")

    news.enricher.enrich_pending(batch_size=5)

    article.refresh_from_db()
    assert article.lead == "Банк России сохранил ставку 14%."
    assert article.text == ".\nТекст статьи."


def test_page_without_text_still_keeps_original_link(news, fetcher):
    article = make_article()
    fetcher.pages[LINK] = FetchedArticle("https://www.interfax.ru/1", None)

    news.enricher.enrich_pending(batch_size=5)

    article.refresh_from_db()
    assert article.url == "https://www.interfax.ru/1"
    assert article.enrich_status == EnrichStatus.NO_TEXT


def test_failed_download_is_retried_once_and_then_given_up(news, fetcher):
    article = make_article(priority=100)
    fetcher.pages[LINK] = FetchError("rate limited")

    news.enricher.enrich_pending(batch_size=5)
    article.refresh_from_db()
    assert article.enrich_status == EnrichStatus.PENDING
    assert article.enrich_attempts == 1
    assert article.enrich_priority == 1

    news.enricher.enrich_pending(batch_size=5)
    article.refresh_from_db()
    assert article.enrich_status == EnrichStatus.FAILED
    assert "rate limited" in article.enrich_error


def test_articles_nobody_asked_for_are_not_downloaded(news, fetcher):
    make_article(priority=0)

    assert news.enricher.enrich_pending(batch_size=5) == 0
    assert fetcher.calls == []


def test_most_recently_requested_articles_go_first(news, fetcher):
    make_article("art_old", priority=5, link="https://news.example/old")
    make_article("art_new", priority=10, link="https://news.example/new")

    news.enricher.enrich_pending(batch_size=1)

    assert fetcher.calls == ["https://news.example/new"]


def test_unexpected_error_on_one_article_does_not_stop_the_queue(news, fetcher):
    broken = make_article("art_broken", priority=10, link="https://news.example/broken")
    fine = make_article("art_fine", priority=5, link="https://news.example/fine")
    fetcher.pages["https://news.example/broken"] = RuntimeError("разбор страницы упал")
    fetcher.pages["https://news.example/fine"] = FetchedArticle(
        "https://www.interfax.ru/2", "Текст."
    )

    processed = news.enricher.enrich_pending(batch_size=5)

    broken.refresh_from_db()
    fine.refresh_from_db()
    assert processed == 2
    assert broken.enrich_attempts == 1
    assert "разбор страницы упал" in broken.enrich_error
    assert fine.enrich_status == EnrichStatus.DONE

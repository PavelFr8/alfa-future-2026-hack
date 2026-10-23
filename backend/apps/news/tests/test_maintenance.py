from datetime import timedelta

import pytest

from apps.news.application.maintenance import clean_up, collect_status
from apps.news.application.search import SearchQuery
from apps.news.config import ParserSettings
from apps.news.models import Article, ArticleTopic, ToolCall, Topic

from .fakes import NOW, raw_article

pytestmark = pytest.mark.django_db


def make_article(article_id: str, days_ago: int) -> Article:
    return Article.objects.create(
        id=article_id,
        source_link=f"https://news.example/{article_id}",
        title=article_id,
        published_at=NOW - timedelta(days=days_ago),
        fetched_at=NOW,
        cluster_id=article_id,
    )


def make_topic(topic_id: str, kind: str, fetched_days_ago: int) -> Topic:
    return Topic.objects.create(
        id=topic_id,
        kind=kind,
        title=topic_id,
        queries=[topic_id],
        fetched_at=NOW - timedelta(days=fetched_days_ago),
    )


def test_cleanup_removes_only_data_past_its_retention():
    make_article("art_old", days_ago=100)
    make_article("art_recent", days_ago=10)
    make_topic("query:old", "query", fetched_days_ago=8)
    make_topic("query:recent", "query", fetched_days_ago=1)
    make_topic("macro:key_rate", "macro", fetched_days_ago=30)
    ToolCall.objects.create(caller="agent", tool="search_news")
    old_call = ToolCall.objects.create(caller="agent", tool="search_news")
    ToolCall.objects.filter(pk=old_call.pk).update(created_at=NOW - timedelta(days=31))

    report = clean_up(NOW, retention_days=90)

    assert (report.articles, report.keyword_topics, report.tool_calls) == (1, 1, 1)
    assert list(Article.objects.values_list("id", flat=True)) == ["art_recent"]
    assert set(Topic.objects.values_list("id", flat=True)) == {"query:recent", "macro:key_rate"}
    assert ToolCall.objects.count() == 1


def test_status_shows_cache_queue_and_recent_searches(news, source, clock):
    source.articles["ключевая ставка ЦБ"] = [raw_article("ЦБ сохранил ключевую ставку 14%")]
    news.search.search(SearchQuery(topic_ids=("macro:key_rate",)))

    status = collect_status(clock.now(), ParserSettings(), using_backup_source=True)

    assert status.using_backup_source is True
    assert (status.topics_total, status.topics_fresh, status.topics_failing) == (1, 1, 0)
    assert (status.articles_total, status.articles_with_text, status.text_queue) == (1, 0, 1)
    assert status.searches_last_hour == 1
    assert status.last_search_at is not None


def test_cleanup_unlinks_articles_whose_title_is_not_about_the_topic():
    topic = make_topic("macro:key_rate", "macro", fetched_days_ago=0)
    on_topic = make_article("art_rate", days_ago=1)
    off_topic = make_article("art_award", days_ago=1)
    Article.objects.filter(pk=on_topic.pk).update(title="ЦБ сохранил ключевую ставку 14%")
    Article.objects.filter(pk=off_topic.pk).update(title="Пищевикам вручили награды")
    ArticleTopic.objects.create(article=on_topic, topic=topic)
    ArticleTopic.objects.create(article=off_topic, topic=topic)

    report = clean_up(NOW, retention_days=90)

    assert report.off_topic_links == 1
    assert list(topic.articles.values_list("id", flat=True)) == ["art_rate"]

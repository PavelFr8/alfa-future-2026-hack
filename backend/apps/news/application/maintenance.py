"""Обслуживание парсера: чистка старых данных и сводка состояния для эксплуатации."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from django.db.models import Max, Q

from ..config import ParserSettings
from ..domain.articles import EnrichStatus
from ..domain.catalog import known_topic
from ..domain.topics import TopicKind
from ..models import Article, ArticleTopic, ToolCall, Topic

# Тема по ключевым словам нужна, пока её спрашивают; через неделю тишины её можно забыть.
UNUSED_KEYWORD_TOPIC_AGE = timedelta(days=7)
CALL_LOG_RETENTION = timedelta(days=30)


@dataclass(frozen=True)
class CleanupReport:
    articles: int
    keyword_topics: int
    tool_calls: int
    off_topic_links: int


@dataclass(frozen=True)
class ParserStatus:
    using_backup_source: bool
    topics_total: int
    topics_fresh: int
    topics_failing: int
    articles_total: int
    articles_with_text: int
    text_queue: int
    searches_last_hour: int
    last_search_at: datetime | None


def clean_up(now: datetime, retention_days: int) -> CleanupReport:
    """Удаляет статьи старше срока хранения, заброшенные темы по ключевым словам и старый журнал."""
    _, articles = Article.objects.filter(
        published_at__lt=now - timedelta(days=retention_days)
    ).delete()

    unused_since = now - UNUSED_KEYWORD_TOPIC_AGE
    _, topics = Topic.objects.filter(
        Q(fetched_at__lt=unused_since) | Q(fetched_at__isnull=True, created_at__lt=unused_since),
        kind=TopicKind.QUERY,
    ).delete()

    _, calls = ToolCall.objects.filter(created_at__lt=now - CALL_LOG_RETENTION).delete()

    return CleanupReport(
        articles=articles.get("news.Article", 0),
        keyword_topics=topics.get("news.Topic", 0),
        tool_calls=calls.get("news.ToolCall", 0),
        off_topic_links=_unlink_off_topic_articles(),
    )


def _unlink_off_topic_articles() -> int:
    """Снимает с тем статьи, заголовок которых не про тему: их сохранили до того, как у тем
    появились слова для проверки заголовка (TopicSpec.covers), или словарь с тех пор уточнили."""
    removed = 0
    for topic_id, kind, title in Topic.objects.values_list("pk", "kind", "title"):
        spec = known_topic(topic_id, kind, title)
        if spec is None or not spec.title_words:
            continue
        links = ArticleTopic.objects.filter(topic_id=topic_id)
        off_topic = [
            link_id
            for link_id, article_title in links.values_list("pk", "article__title")
            if not spec.covers(article_title)
        ]
        removed += ArticleTopic.objects.filter(pk__in=off_topic).delete()[0]
    return removed


def collect_status(
    now: datetime, settings: ParserSettings, using_backup_source: bool
) -> ParserStatus:
    searches = ToolCall.objects.filter(tool="search_news")
    return ParserStatus(
        using_backup_source=using_backup_source,
        topics_total=Topic.objects.count(),
        topics_fresh=Topic.objects.filter(fetched_at__gte=now - settings.topic_ttl).count(),
        topics_failing=Topic.objects.exclude(last_error="").count(),
        articles_total=Article.objects.count(),
        articles_with_text=Article.objects.filter(enrich_status=EnrichStatus.DONE).count(),
        text_queue=Article.objects.filter(
            enrich_status=EnrichStatus.PENDING, enrich_priority__gt=0
        ).count(),
        searches_last_hour=searches.filter(created_at__gte=now - timedelta(hours=1)).count(),
        last_search_at=searches.aggregate(last=Max("created_at"))["last"],
    )

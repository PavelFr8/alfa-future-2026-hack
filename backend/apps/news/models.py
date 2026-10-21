from django.db import models

from .domain.articles import EnrichStatus
from .domain.topics import TopicKind


class Topic(models.Model):
    """Тема новостей и время её последней загрузки — по нему считается свежесть кэша."""

    id = models.CharField(primary_key=True, max_length=100)
    kind = models.CharField(max_length=16, choices=[(kind, kind) for kind in TopicKind])
    title = models.CharField(max_length=255)
    queries = models.JSONField(default=list)
    fetched_at = models.DateTimeField(null=True, blank=True)
    # Пока время не истекло, тему обновляет другой запрос или процесс.
    refreshing_until = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
        verbose_name = "тема"
        verbose_name_plural = "темы"

    def __str__(self) -> str:
        return self.id


class Article(models.Model):
    """Статья из поиска. Не удаляется и не заменяется: на неё могут ссылаться ответы агента."""

    id = models.CharField(primary_key=True, max_length=24)
    source_link = models.TextField()
    url = models.TextField(blank=True)
    title = models.TextField()
    source_name = models.CharField(max_length=255, blank=True)
    source_domain = models.CharField(max_length=255, blank=True)
    published_at = models.DateTimeField(db_index=True)
    fetched_at = models.DateTimeField()
    # Похожие заметки разных изданий об одном событии получают общий cluster_id.
    cluster_id = models.CharField(max_length=24, db_index=True)
    lead = models.TextField(blank=True)
    text = models.TextField(blank=True)
    enrich_status = models.CharField(
        max_length=16,
        choices=[(status, status) for status in EnrichStatus],
        default=EnrichStatus.PENDING,
    )
    # Чем больше, тем раньше worker скачает текст. 0 — текст пока никому не нужен.
    enrich_priority = models.BigIntegerField(default=0)
    enrich_attempts = models.PositiveSmallIntegerField(default=0)
    enrich_error = models.TextField(blank=True)
    enriched_at = models.DateTimeField(null=True, blank=True)
    topics = models.ManyToManyField(Topic, through="ArticleTopic", related_name="articles")

    class Meta:
        ordering = ["-published_at"]
        indexes = [models.Index(fields=["enrich_status", "-enrich_priority"])]
        verbose_name = "статья"
        verbose_name_plural = "статьи"

    def __str__(self) -> str:
        return self.title


class ArticleTopic(models.Model):
    article = models.ForeignKey(Article, on_delete=models.CASCADE)
    topic = models.ForeignKey(Topic, on_delete=models.CASCADE)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["article", "topic"], name="unique_article_topic")
        ]


class ToolCall(models.Model):
    """Журнал обращений к парсеру: кто, что искал и какие статьи получил."""

    caller = models.CharField(max_length=100)
    tool = models.CharField(max_length=64)
    params = models.JSONField(default=dict)
    result_ids = models.JSONField(default=list)
    duration_ms = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "вызов парсера"
        verbose_name_plural = "вызовы парсера"

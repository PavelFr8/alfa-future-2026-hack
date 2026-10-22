from django.core.management.base import BaseCommand
from django.db import transaction

from apps.news.models import Article, Topic
from apps.summaries.models import Summary


class Command(BaseCommand):
    help = (
        "Перед показом: удаляет сводки и скачанные новости, чтобы поиск снова шёл вживую "
        "из источников. Клиенты и компании остаются."
    )

    def handle(self, *args, **options):
        with transaction.atomic():
            _, summaries = Summary.objects.all().delete()
            _, articles = Article.objects.all().delete()
            # Без даты загрузки тема считается незагруженной, и поиск идёт в источники заново.
            topics = Topic.objects.update(fetched_at=None, refreshing_until=None, last_error="")
        self.stdout.write(
            f"Удалено сводок: {summaries.get('summaries.Summary', 0)}, "
            f"статей: {articles.get('news.Article', 0)}. "
            f"Новости по {topics} темам будут загружены заново."
        )

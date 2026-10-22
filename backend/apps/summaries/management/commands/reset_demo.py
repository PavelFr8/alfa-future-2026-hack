from django.core.management.base import BaseCommand
from django.db import transaction

from apps.news.models import Article, Topic
from apps.summaries.models import Summary


class Command(BaseCommand):
    help = (
        "Перед показом: удаляет сводки и скачанные новости, чтобы поиск снова шёл вживую "
        "из источников. Клиенты и компании остаются."
    )

    def add_arguments(self, parser):
        parser.add_argument("--yes", action="store_true", help="не спрашивать подтверждение")

    def handle(self, *args, **options):
        # Удаление не отменить, поэтому без --yes команда переспрашивает.
        if not options["yes"]:
            answer = input("Удалить все сводки и скачанные новости? [y/N] ")
            if answer.strip().lower() not in ("y", "yes", "д", "да"):
                self.stdout.write("Ничего не удалено.")
                return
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

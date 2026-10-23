from django.core.management.base import BaseCommand

from apps.news.application.maintenance import clean_up
from apps.news.container import get_parser


class Command(BaseCommand):
    help = "Удаляет старые статьи, заброшенные темы по ключевым словам и старый журнал вызовов."

    def handle(self, *args, **options):
        parser = get_parser()
        report = clean_up(parser.clock.now(), parser.settings.retention_days)
        self.stdout.write(
            f"Удалено статей: {report.articles}, тем по ключевым словам: "
            f"{report.keyword_topics}, записей журнала: {report.tool_calls}. "
            f"Снято с тем статей не про тему: {report.off_topic_links}."
        )

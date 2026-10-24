from django.core.management.base import BaseCommand

from apps.news.application.refresh import RefreshStatus
from apps.news.application.warmup import build_warmup_plan
from apps.news.container import get_parser


class Command(BaseCommand):
    help = "Прогревает кэш: обновляет устаревшие темы компаний из данных, от частых к редким."

    def add_arguments(self, parser):
        parser.add_argument(
            "--limit", type=int, default=None, help="Только столько самых востребованных тем."
        )

    def handle(self, *args, limit: int | None, **options):
        plan = build_warmup_plan(limit)
        self.stdout.write(f"Тем в плане: {len(plan)}")

        report = get_parser().warmup.run(plan)

        for outcome in report.outcomes:
            if outcome.status is RefreshStatus.FRESH:
                continue
            line = f"  {outcome.topic_id}: {outcome.status}, новых статей {outcome.new_articles}"
            self.stdout.write(f"{line} — {outcome.error}" if outcome.error else line)
        self.stdout.write(self.style.SUCCESS(f"Готово: {report.summary()}"))

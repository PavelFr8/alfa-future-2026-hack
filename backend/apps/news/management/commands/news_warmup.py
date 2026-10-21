from django.core.management.base import BaseCommand

from apps.news.application.warmup import WARMUP_COUNTRIES, WARMUP_INDUSTRIES, build_warmup_plan
from apps.news.container import get_parser


class Command(BaseCommand):
    help = "Прогревает кэш: загружает макротемы, главные отрасли и страны внешней торговли."

    def add_arguments(self, parser):
        parser.add_argument("--industries", type=int, default=WARMUP_INDUSTRIES)
        parser.add_argument("--countries", type=int, default=WARMUP_COUNTRIES)

    def handle(self, *args, industries: int, countries: int, **options):
        plan = build_warmup_plan(industries, countries)
        self.stdout.write(f"Прогреваю тем: {len(plan)}")

        report = get_parser().warmup.run(plan)

        for outcome in report.outcomes:
            line = f"  {outcome.topic_id}: {outcome.status}, новых статей {outcome.new_articles}"
            self.stdout.write(f"{line} — {outcome.error}" if outcome.error else line)
        self.stdout.write(
            self.style.SUCCESS(f"Готово. В очереди на загрузку текста: {report.queued_for_text}")
        )

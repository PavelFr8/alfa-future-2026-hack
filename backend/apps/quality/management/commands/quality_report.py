from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.quality.metrics import collect_quality, format_target, format_value


class Command(BaseCommand):
    help = (
        "Метрики качества сводок за период. С --fail-on-alert завершается с ошибкой, если "
        "метрика не дотягивает до цели: так её удобно запускать по расписанию и слать алерт."
    )

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=7, help="За сколько дней, по умолчанию 7")
        parser.add_argument("--fail-on-alert", action="store_true")

    def handle(self, *args, days, fail_on_alert, **options):
        if days < 1:
            raise CommandError("--days должен быть не меньше 1.")
        report = collect_quality(timezone.now(), days)
        self.stdout.write(f"Качество сводок за {days} дн., до {report.until:%d.%m.%Y %H:%M} UTC")
        for group in report.groups:
            self.stdout.write(f"\n{group.title}")
            for metric in group.metrics:
                mark = {"ok": "✓", "alert": "!", "info": " ", "no_data": "–"}[metric.status]
                target = format_target(metric)
                self.stdout.write(
                    f"  {mark} {metric.title}: {format_value(metric.value, metric.unit)}"
                    + (f" ({target})" if target else "")
                )
        if report.alerts:
            titles = ", ".join(metric.title for metric in report.alerts)
            self.stdout.write(f"\nНе дотягивают до цели: {titles}")
            if fail_on_alert:
                raise CommandError(f"Метрик ниже цели: {len(report.alerts)}.")

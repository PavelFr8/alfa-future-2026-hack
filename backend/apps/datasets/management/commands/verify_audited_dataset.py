"""Read-only verification of the active database snapshot."""

from django.core.management.base import BaseCommand, CommandError

from apps.datasets.context import active_snapshot
from apps.datasets.verification import verify_snapshot


class Command(BaseCommand):
    help = "Пересчитать API-показатели из исходных строк БД и сверить активный срез."

    def handle(self, **options):
        snapshot = active_snapshot()
        if snapshot is None:
            raise CommandError("Активный аудированный срез не загружен.")
        try:
            counts = verify_snapshot(snapshot)
        except ValueError as error:
            raise CommandError(f"Сверка не пройдена: {error}") from None
        self.stdout.write(self.style.SUCCESS(f"Сверка пройдена: {snapshot.pk}; {counts}"))

from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from apps.datasets.importing import import_snapshot


class Command(BaseCommand):
    help = "Сверить raw и аудированные витрины, сохранить и атомарно активировать срез."

    def add_arguments(self, parser):
        parser.add_argument("--raw-dir", type=Path, default=settings.DATA_DIR / "raw")
        parser.add_argument("--features-dir", type=Path, required=True)

    def handle(self, raw_dir, features_dir, **options):
        try:
            snapshot = import_snapshot(raw_dir, features_dir)
        except (ValueError, OSError, KeyError) as error:
            raise CommandError(f"Импорт отменён: {error}") from None
        # После загрузки миллиона платежей у базы нет статистики, и она перебирает весь срез
        # вместо индекса по компании: профиль на SQLite строился 13 секунд вместо долей секунды.
        with connection.cursor() as cursor:
            cursor.execute("ANALYZE")
        self.stdout.write(f"Активный срез: {snapshot.pk}; проверки: {snapshot.checks}")

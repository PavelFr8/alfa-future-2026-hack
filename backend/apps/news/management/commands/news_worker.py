import logging
import signal
import threading

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import DatabaseError, close_old_connections

from apps.news.container import get_parser

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Фоновый процесс парсера: импорт компаний, прогрев кэша, загрузка текстов статей."

    def add_arguments(self, parser):
        parser.add_argument("--batch-size", type=int, default=6)
        parser.add_argument("--idle-seconds", type=float, default=3.0)
        parser.add_argument("--once", action="store_true", help="Обработать одну пачку и выйти.")

    def handle(self, *args, batch_size: int, idle_seconds: float, once: bool, **options):
        stop = threading.Event()
        signal.signal(signal.SIGTERM, lambda *_: stop.set())

        self._import_data()
        news = get_parser()
        if news.settings.warmup_enabled and not stop.is_set():
            self._warm_up()

        self.stdout.write("Жду статьи, для которых нужен текст.")
        while not stop.is_set():
            # Вне HTTP-запросов Django сам соединения не обновляет — делаем это на каждом круге.
            close_old_connections()
            try:
                processed = news.enricher.enrich_pending(batch_size)
            except DatabaseError:
                # Например, Postgres перезапустился: на следующем круге соединение откроется заново.
                logger.exception("Не удалось обработать очередь статей")
                processed = 0
            if once:
                break
            if not processed:
                stop.wait(idle_seconds)

    def _import_data(self):
        features_dir = settings.DATA_DIR / "processed" / "audit-v1"
        if (features_dir / "manifest.json").exists():
            call_command(
                "import_audited_dataset",
                raw_dir=settings.DATA_DIR / "raw",
                features_dir=features_dir,
            )
        else:
            from apps.datasets.context import active_snapshot

            if active_snapshot():
                self.stdout.write("Использую активный аудированный срез.")
            else:
                self.stderr.write("Витрины аудита не найдены: групповые статусы недоступны.")
                call_command("import_companies", if_empty=True)

    def _warm_up(self) -> None:
        try:
            call_command("news_warmup")
        except Exception:
            # Без прогрева парсер работает, просто первые запросы будут медленнее.
            logger.exception("Прогрев кэша не удался")

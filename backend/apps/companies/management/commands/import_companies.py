from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.companies.importer import COMPANIES_FILE, PAYMENTS_FILE
from apps.companies.models import Company
from apps.companies.services import import_dataset


class Command(BaseCommand):
    help = "Загружает компании и их крупнейших контрагентов из CSV кейса."

    def add_arguments(self, parser):
        parser.add_argument("--data-dir", type=Path, default=settings.DATA_DIR / "raw")
        parser.add_argument("--top-counterparties", type=int, default=3)
        parser.add_argument(
            "--if-empty",
            action="store_true",
            help="Ничего не делать, если компании уже загружены.",
        )

    def handle(self, *args, data_dir: Path, top_counterparties: int, if_empty: bool, **options):
        if if_empty and Company.objects.exists():
            self.stdout.write("Компании уже загружены, импорт не нужен.")
            return

        companies_csv = data_dir / COMPANIES_FILE
        if not companies_csv.exists():
            self.stderr.write(self.style.WARNING(f"Нет файла {companies_csv}, импорт пропущен."))
            return

        payments_csv = data_dir / PAYMENTS_FILE
        if not payments_csv.exists():
            self.stderr.write(
                self.style.WARNING(f"Нет файла {payments_csv}, контрагенты не загружены.")
            )
            payments_csv = None

        try:
            report = import_dataset(companies_csv, payments_csv, top_n=top_counterparties)
        except ValueError as error:
            raise CommandError(str(error)) from None
        if report.skipped_ids:
            self.stderr.write(
                self.style.WARNING(
                    "Пропущены id, под которыми в файле записаны разные компании: "
                    + ", ".join(sorted(report.skipped_ids))
                )
            )
        self.stdout.write(
            self.style.SUCCESS(
                f"Компаний: {report.companies}, связей с контрагентами: {report.counterparties}."
            )
        )

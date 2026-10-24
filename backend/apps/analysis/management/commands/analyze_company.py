import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from agent.artifacts import save_bundle
from agent.container import analysis_runner
from agent.llm import AgentError


class Command(BaseCommand):
    help = "Анализ компании: итоговый HTML/Markdown, JSON, фактчек, источники и ZIP-комплект."

    def add_arguments(self, parser):
        parser.add_argument("company_id")
        parser.add_argument(
            "--output-dir",
            type=Path,
            default=settings.ANALYSIS_REPORTS_DIR,
            help="Каталог комплектов отчётов (каждый запуск — отдельная папка).",
        )
        parser.add_argument("--limit", type=int, default=10, help="От 1 до 20 событий.")
        parser.add_argument("--output", type=Path, help="Записать JSON в файл вместо stdout.")

    def handle(self, company_id, limit, output, output_dir, **options):
        if not 1 <= limit <= 20:
            raise CommandError("--limit должен быть от 1 до 20.")
        try:
            with analysis_runner() as runner:
                report = runner.run(company_id, limit=limit)
            report["artifacts"] = save_bundle(report, output_dir)
            self.stderr.write(f"Комплект отчёта: {report['artifacts']['directory']}")
            content = json.dumps(report, ensure_ascii=False, indent=2)
            if output is not None:
                output.write_text(content + "\n", encoding="utf-8")
                self.stderr.write(f"Отчёт сохранён: {output}")
            else:
                self.stdout.write(content)
        except (AgentError, OSError, ValueError) as error:
            raise CommandError(str(error)) from None

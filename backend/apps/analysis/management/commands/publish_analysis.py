"""Publish a saved analysis without paying for another search/research/review cycle."""

import json
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from agent.artifacts import save_bundle
from agent.container import analysis_runner
from agent.llm import AgentError
from agent.reporting import check_sources, claims_catalog, publish
from agent.schemas.outputs import EditorialReview, Narrative


class Command(BaseCommand):
    help = "Подготовить Markdown/HTML и фактчек из сохранённого JSON анализа."

    def add_arguments(self, parser):
        parser.add_argument("input", type=Path)
        parser.add_argument("--output-dir", type=Path, default=settings.ANALYSIS_REPORTS_DIR)
        parser.add_argument(
            "--offline", action="store_true", help="Без LLM: проверенный базовый текст."
        )

    def handle(self, input, output_dir, offline, **options):
        try:
            report = deepcopy(json.loads(input.read_text(encoding="utf-8")))
            required = {
                "company_id",
                "run_id",
                "as_of",
                "company",
                "facts",
                "findings",
                "recommendations",
                "sources",
                "trace",
                "limitations",
            }
            if not isinstance(report, dict) or not required <= set(report):
                raise ValueError("Файл не соответствует контракту анализа.")
            if not check_sources(report)["all_supported"]:
                raise ValueError("В исходном отчёте есть неподтверждённые цитаты или ссылки.")
            previous_publication = report.get("final_report", {})
            trace_start = len(report["trace"])
            report["origin_run_id"] = report["run_id"]
            report["run_id"] = uuid4().hex
            grounded = report.get("pipeline") == "grounded"
            report["schema_version"] = "4.0" if grounded else "3.0"
            for key in ("artifacts", "final_report", "fact_check"):
                report.pop(key, None)
            draft, review = {}, {}
            if offline and previous_publication:
                draft = previous_publication.get("narrative", {})
                review = {
                    "approved_sections": [
                        item["section"]
                        for item in previous_publication.get("editorial_checks", [])
                        if item["approved"]
                    ],
                    "issues": previous_publication.get("editorial_review", {}).get("issues", []),
                    "method": "retained_previously_approved_sections",
                }
            canonical = report.get("analysis_mode") == "expert_cards"
            if not offline and not canonical:
                publication_trace = []
                try:
                    with analysis_runner() as runner:
                        claims = claims_catalog(report)
                        draft = runner._publication_step(
                            "report_writer",
                            Narrative,
                            {
                                "claims": claims,
                                "limitations": report["limitations"],
                            },
                            publication_trace,
                        )
                        review = runner._publication_step(
                            "report_checker",
                            EditorialReview,
                            {
                                "claims": claims,
                                "narrative": draft,
                            },
                            publication_trace,
                        )
                except AgentError as error:
                    report["limitations"].append(f"Редактор недоступен: {error}")
                    draft, review = {}, {}
                finally:
                    report["trace"].extend(publication_trace)
            report["publication"] = {
                "mode": "canonical_cards" if canonical else "offline" if offline else "model",
                "new_model_calls": len(report["trace"]) - trace_start,
                "new_tokens": sum(
                    item.get("usage", {}).get("total_tokens", 0)
                    for item in report["trace"][trace_start:]
                ),
            }
            publish(report, draft, review)
            report["artifacts"] = save_bundle(report, output_dir)
            self.stdout.write(json.dumps(report["artifacts"], ensure_ascii=False, indent=2))
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise CommandError(str(error)) from None

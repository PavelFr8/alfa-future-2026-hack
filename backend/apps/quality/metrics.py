"""Метрики качества сводок: контент, персонализация, ИИ-агент, отзывы клиентов и экспертов.

Всё считается из того, что сервис и так хранит: отчёта агента в Summary.result (trace,
покрытие фактов, признаки компании и цитаты банка в выводах), работ агента Run, отзывов
клиентов и оценок экспертов. Отдельно события для метрик не собираются.
"""

import math
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from agent.completion import analysis_completion
from agent.grounding import CHECK_DIMENSIONS
from apps.summaries.models import Feedback, Run, Summary

from .models import ExpertReview

# Причину, которую потом уберут из формы, старые отзывы всё равно содержат.
REASON_LABELS = dict(Feedback.Reason.choices)


@dataclass(frozen=True)
class Metric:
    key: str
    title: str
    value: float | None
    unit: str  # share, seconds, count, tokens, score
    target: float | None = None
    # У времени и доли отказов цель — не выше, у остальных метрик — не ниже.
    lower_is_better: bool = False
    hint: str = ""

    @property
    def status(self) -> str:
        if self.value is None:
            return "no_data"
        if self.target is None:
            return "info"
        reached = self.value <= self.target if self.lower_is_better else self.value >= self.target
        return "ok" if reached else "alert"


@dataclass(frozen=True)
class MetricGroup:
    title: str
    metrics: tuple[Metric, ...]


@dataclass(frozen=True)
class Day:
    day: date
    completed: int
    partial: int
    failed: int


@dataclass(frozen=True)
class QualityReport:
    since: datetime
    until: datetime
    groups: tuple[MetricGroup, ...]
    days: tuple[Day, ...]
    # Причины оценки «не помогло» и сколько раз их называли, частые сверху.
    reasons: tuple[tuple[str, int], ...]

    @property
    def alerts(self) -> list[Metric]:
        return [m for group in self.groups for m in group.metrics if m.status == "alert"]


def collect_quality(now: datetime, days: int) -> QualityReport:
    since = now - timedelta(days=days)
    summaries = list(
        Summary.objects.filter(created_at__gte=since, created_at__lte=now, result__isnull=False)
    )
    reports = {
        summary.pk: report
        for summary in summaries
        if (report := summary.result.get("expert_analysis"))
        and report.get("analysis_mode") == "expert_cards"
    }
    runs = list(
        Run.objects.filter(created_at__gte=since, created_at__lte=now).exclude(
            status__in=[Run.Status.RUNNING, Run.Status.CANCELLED]
        )
    )
    feedback = list(Feedback.objects.filter(updated_at__gte=since, updated_at__lte=now))
    reviews = list(ExpertReview.objects.filter(summary__in=summaries))
    return QualityReport(
        since=since,
        until=now,
        groups=(
            _content(list(reports.values())),
            _personalization(summaries, reports),
            _agent(runs, list(reports.values())),
            _clients(feedback, summaries),
            _experts(reviews, summaries),
        ),
        days=_days(since, now, runs, reports),
        reasons=tuple(
            (REASON_LABELS.get(reason, reason), times)
            for reason, times in Counter(
                reason
                for item in feedback
                if item.verdict == Feedback.Verdict.NOT_USEFUL
                for reason in item.reasons
            ).most_common()
        ),
    )


def _content(reports: list[dict]) -> MetricGroup:
    coverage = [analysis_completion(report) for report in reports]
    numbers = [item["coverage"] for item in coverage]
    return MetricGroup(
        "Контент",
        (
            Metric(
                "completed_share",
                "Сводки без пропущенных шагов",
                _share(sum(item["status"] == "completed" for item in coverage), len(coverage)),
                "share",
                target=0.8,
                hint="Все факты разобраны, и ни один этап агента не сорвался.",
            ),
            Metric(
                "facts_interpreted_share",
                "Факты с проверенным выводом",
                _share(
                    sum(n["interpreted_facts"] for n in numbers),
                    sum(n["verified_facts"] for n in numbers),
                ),
                "share",
                target=0.8,
                hint="Доля подтверждённых фактов, по которым ревьюер одобрил вывод для компании.",
            ),
            Metric(
                "publications_used_share",
                "Статьи, давшие факты",
                _share(
                    sum(n["supporting_publications"] for n in numbers),
                    sum(n["selected_publications"] for n in numbers),
                ),
                "share",
                target=0.5,
                hint="Доля статей, переданных агенту, из которых подтверждён хотя бы один факт.",
            ),
            Metric(
                "bank_cited_share",
                "Сводки с цитатой аналитики банка",
                _share(sum(_cites_bank(report) for report in reports), len(reports)),
                "share",
                target=0.5,
                hint="Хотя бы один вывод опирается на дословную цитату из материалов банка.",
            ),
        ),
    )


def _personalization(summaries: list[Summary], reports: dict[str, dict]) -> MetricGroup:
    cards = [card for report in reports.values() for card in _cards(report)]
    events = {summary_id: _events(report) for summary_id, report in reports.items()}
    main_topics = [topic for topics in events.values() for topic in topics.values()]
    return MetricGroup(
        "Персонализация",
        (
            Metric(
                "cards_with_profile_share",
                "Выводы с признаками компании",
                _share(sum(bool(card.get("company_fields")) for card in cards), len(cards)),
                "share",
                target=0.9,
                hint="Вывод ссылается на признаки профиля: отрасль, продукты, платежи, ВЭД.",
            ),
            Metric(
                "profile_fields_per_summary",
                "Признаков компании на сводку",
                _average(
                    [
                        len(
                            {
                                field
                                for card in _cards(report)
                                for field in card.get("company_fields", [])
                            }
                        )
                        for report in reports.values()
                    ]
                ),
                "count",
                target=3,
                hint="Сколько разных признаков профиля использовано в выводах одной сводки.",
            ),
            Metric(
                "own_topics_share",
                "События по темам компании",
                _share(
                    sum(not topic.startswith("macro:") for topic in main_topics), len(main_topics)
                ),
                "share",
                target=0.4,
                hint="Доля событий из тем отрасли, стран ВЭД и региона, а не общих макротем.",
            ),
            Metric(
                "unique_events_share",
                "События, которых нет у других компаний",
                _unique_events_share(summaries, events),
                "share",
                target=0.3,
                hint="Средняя доля событий сводки, не попавших в сводки других компаний.",
            ),
            Metric(
                "offers_share",
                "Сводки с продуктом банка",
                _share(sum(bool(s.result.get("offers")) for s in summaries), len(summaries)),
                "share",
                hint="Нативная реклама: продукт банка рядом с выводом, к которому он подходит.",
            ),
        ),
    )


def _agent(runs: list[Run], reports: list[dict]) -> MetricGroup:
    trace = [item for report in reports for item in report.get("trace", [])]
    checks = [row for item in trace for row in item.get("assessments", [])]
    calls = [item for item in trace if "usage" in item]
    return MetricGroup(
        "ИИ-агент",
        (
            Metric(
                "summary_success_share",
                "Сводки без сбоя",
                _success_share(runs, Run.Kind.SUMMARY),
                "share",
                target=0.95,
            ),
            Metric(
                "answer_success_share",
                "Ответы на вопросы без сбоя",
                _success_share(runs, Run.Kind.ANSWER),
                "share",
                target=0.95,
            ),
            Metric(
                "summary_p95_seconds",
                "Время сводки, 95-й перцентиль",
                _p95_seconds(runs, Run.Kind.SUMMARY),
                "seconds",
                target=600,
                lower_is_better=True,
                hint="От нажатия «Получить сводку» до готового отчёта, вместе с очередью.",
            ),
            Metric(
                "answer_p95_seconds",
                "Время ответа, 95-й перцентиль",
                _p95_seconds(runs, Run.Kind.ANSWER),
                "seconds",
                target=90,
                lower_is_better=True,
            ),
            Metric(
                "review_rejected_share",
                "Выводы, возвращённые ревьюером",
                _share(sum(not _approved(row) for row in checks), len(checks)),
                "share",
                target=0.3,
                lower_is_better=True,
                hint="Рост значит, что эксперт-агент расходится с требованиями ревьюера.",
            ),
            Metric(
                "json_repairs_share",
                "Ответы модели не по схеме",
                _share(sum(bool(item.get("response_retry")) for item in calls), len(calls)),
                "share",
                target=0.05,
                lower_is_better=True,
                hint="Вызовы, после которых модель переспрашивали из-за неверного JSON.",
            ),
            Metric(
                "tokens_per_summary",
                "Токенов на сводку",
                _average(
                    [
                        sum(
                            item.get("usage", {}).get("total_tokens") or 0
                            for item in report.get("trace", [])
                        )
                        for report in reports
                    ]
                ),
                "tokens",
                hint="Расход дневного лимита ключа; потолок одной сводки — LLM_MAX_TOTAL_TOKENS.",
            ),
        ),
    )


def _clients(feedback: list[Feedback], summaries: list[Summary]) -> MetricGroup:
    on_summaries = [item for item in feedback if item.message_id is None]
    on_answers = [item for item in feedback if item.message_id is not None]
    rated = {item.summary_id for item in on_summaries}
    return MetricGroup(
        "Отзывы клиентов",
        (
            Metric(
                "summary_useful_share",
                "Сводка помогла",
                _useful_share(on_summaries),
                "share",
                target=0.7,
            ),
            Metric(
                "answer_useful_share",
                "Ответ на вопрос помог",
                _useful_share(on_answers),
                "share",
                target=0.7,
            ),
            Metric(
                "rated_share",
                "Сводки с оценкой клиента",
                _share(sum(summary.pk in rated for summary in summaries), len(summaries)),
                "share",
                hint="Если оценок мало, доля «помогло» говорит о немногих клиентах.",
            ),
        ),
    )


def _experts(reviews: list[ExpertReview], summaries: list[Summary]) -> MetricGroup:
    def agreed(field: str) -> float | None:
        answers = [getattr(r, field) for r in reviews if getattr(r, field) is not None]
        return _share(sum(answers), len(answers))

    return MetricGroup(
        "Оценки экспертов",
        (
            Metric(
                "reviewed_share",
                "Сводки, проверенные экспертом",
                _share(len({review.summary_id for review in reviews}), len(summaries)),
                "share",
                target=0.1,
                hint="Эксперты читают выборку: все сводки с жалобой клиента и часть остальных.",
            ),
            Metric(
                "facts_correct_share",
                "Факты и цифры верны",
                agreed("facts_correct"),
                "share",
                target=0.95,
            ),
            Metric("relevant_share", "События важны компании", agreed("relevant"), "share", 0.8),
            Metric("actionable_share", "Выводы применимы", agreed("actionable"), "share", 0.8),
            Metric(
                "bank_view_correct_share",
                "Позиция банка передана верно",
                agreed("bank_view_correct"),
                "share",
                target=0.9,
            ),
            Metric(
                "expert_score",
                "Средняя оценка эксперта",
                _average([review.score for review in reviews]),
                "score",
                target=4,
            ),
        ),
    )


def _days(since: datetime, until: datetime, runs: list[Run], reports: dict) -> tuple[Day, ...]:
    outcomes = defaultdict(Counter)
    for run in runs:
        if run.kind != Run.Kind.SUMMARY:
            continue
        if run.status == Run.Status.FAILED:
            outcome = "failed"
        elif run.summary_id in reports:
            outcome = analysis_completion(reports[run.summary_id])["status"]
        else:
            # Сводка без экспертного разбора — черновая, без выводов ИИ.
            outcome = "partial"
        outcomes[run.created_at.date()][outcome] += 1
    first = since.date()
    return tuple(
        Day(
            day,
            completed=outcomes[day]["completed"],
            partial=outcomes[day]["partial"],
            failed=outcomes[day]["failed"],
        )
        for day in (first + timedelta(days=n) for n in range((until.date() - first).days + 1))
    )


def _cards(report: dict) -> list[dict]:
    return report.get("expert_cards", []) + report.get("strategy_cards", [])


def _cites_bank(report: dict) -> bool:
    return any(
        card.get("grounding", {}).get("draft", {}).get("bank_evidence") for card in _cards(report)
    )


def _events(report: dict) -> dict[str, str]:
    """Событие сводки и его главная тема: первая из тем события (BriefTools.collect кладёт
    их в matched_by, главная — первой)."""
    return {
        source["cluster_id"]: (source.get("matched_by") or ["unknown"])[0]
        for source in report.get("sources", [])
        if source.get("cluster_id")
    }


def _unique_events_share(summaries: list[Summary], events: dict[str, dict]) -> float | None:
    company_of = {summary.pk: summary.company_id for summary in summaries}
    if len({company_of[summary_id] for summary_id in events}) < 2:
        # Сравнивать не с кем: с одной компанией все её события «уникальны».
        return None
    companies = defaultdict(set)
    for summary_id, clusters in events.items():
        for cluster_id in clusters:
            companies[cluster_id].add(company_of[summary_id])
    return _average(
        [
            _share(
                sum(companies[cluster_id] == {company_of[summary_id]} for cluster_id in clusters),
                len(clusters),
            )
            for summary_id, clusters in events.items()
            if clusters
        ]
    )


def _approved(check: dict) -> bool:
    return all(check[key]["supported"] for key in CHECK_DIMENSIONS if key in check)


def _success_share(runs: list[Run], kind: str) -> float | None:
    finished = [run for run in runs if run.kind == kind]
    return _share(sum(run.status == Run.Status.DONE for run in finished), len(finished))


def _p95_seconds(runs: list[Run], kind: str) -> float | None:
    durations = sorted(
        (run.finished_at - run.created_at).total_seconds()
        for run in runs
        if run.kind == kind and run.status == Run.Status.DONE and run.finished_at
    )
    if not durations:
        return None
    return durations[math.ceil(0.95 * len(durations)) - 1]


def _useful_share(feedback: list[Feedback]) -> float | None:
    useful = sum(item.verdict == Feedback.Verdict.USEFUL for item in feedback)
    return _share(useful, len(feedback))


def format_value(value: float | None, unit: str) -> str:
    if value is None:
        return "—"
    if unit == "share":
        return f"{value:.0%}"
    if unit == "seconds":
        minutes, seconds = divmod(round(value), 60)
        if not minutes:
            return f"{seconds} с"
        return f"{minutes} мин {seconds} с" if seconds else f"{minutes} мин"
    if unit == "tokens":
        return f"{value / 1000:.0f} тыс."
    if unit == "score":
        return f"{value:.1f} из 5".replace(".", ",")
    return f"{value:.1f}".replace(".", ",").removesuffix(",0")


def format_target(metric: Metric) -> str:
    if metric.target is None:
        return ""
    sign = "≤" if metric.lower_is_better else "≥"
    return f"цель {sign} {format_value(metric.target, metric.unit)}"


def _share(part: int, whole: int) -> float | None:
    return part / whole if whole else None


def _average(values: list[float | None]) -> float | None:
    known = [value for value in values if value is not None]
    return sum(known) / len(known) if known else None

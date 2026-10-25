"""Мониторинг качества для сотрудников банка: дашборд метрик и экспертная проверка сводок."""

import re

from django.contrib import admin, messages
from django.contrib.admin.views.decorators import staff_member_required
from django.db import IntegrityError
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.summaries.models import Feedback, Run, Summary

from .forms import ExpertReviewForm
from .metrics import (
    REASON_LABELS,
    Day,
    Metric,
    QualityReport,
    collect_quality,
    format_target,
    format_value,
)
from .models import ExpertReview
from .trace import model_calls

PERIODS = (1, 7, 30)
DEFAULT_PERIOD = 7
QUEUE_SIZE = 10
QUEUE_CANDIDATES = 200
COMPLAINTS_SHOWN = 20
# Статус метрики — значком и словами, а не одним цветом.
STATUSES = {
    "ok": ("✓", "В норме"),
    "alert": ("!", "Не дотягивает до цели"),
    "info": ("i", "Для сведения"),
    "no_data": ("–", "Нет данных"),
}
# На графике за месяц подписи у каждого столбца слиплись бы.
LABEL_EVERY_DAYS = 5
UNANSWERED = [Run.Status.FAILED, Run.Status.CANCELLED]


def period(request) -> int:
    raw = request.GET.get("days", "")
    return int(raw) if raw.isdigit() and int(raw) in PERIODS else DEFAULT_PERIOD


@staff_member_required
def dashboard(request):
    days = period(request)
    report = collect_quality(timezone.now(), days)
    complaints = Feedback.objects.filter(
        verdict=Feedback.Verdict.NOT_USEFUL, updated_at__gte=report.since
    ).select_related("summary", "message")[:COMPLAINTS_SHOWN]
    summaries = Summary.objects.filter(created_at__gte=report.since, result__isnull=False)
    return render(
        request,
        "quality/dashboard.html",
        {
            **admin.site.each_context(request),
            "title": "Мониторинг качества",
            "days": days,
            "periods": PERIODS,
            "report": report,
            "groups": [
                (group.title, [present(metric) for metric in group.metrics])
                for group in report.groups
            ],
            "chart": chart(report.days),
            "complaints": [
                {
                    "feedback": item,
                    "answer": plain_text(item.message.text) if item.message else "",
                    "reasons": [REASON_LABELS.get(reason, reason) for reason in item.reasons],
                }
                for item in complaints
            ],
            "queue": review_queue(summaries),
        },
    )


@staff_member_required
def review(request, summary_id: str):
    summary = get_object_or_404(Summary, pk=summary_id)
    own = ExpertReview.objects.filter(summary=summary, reviewer=request.user).first()
    form = ExpertReviewForm(request.POST or None, instance=own)
    if request.method == "POST" and form.is_valid():
        form.instance.summary = summary
        form.instance.reviewer = request.user
        try:
            form.save()
        except IntegrityError:
            # Форму отправили дважды подряд: первая отправка уже сохранила оценку.
            pass
        messages.success(request, "Оценка сохранена.")
        return redirect("quality:review", summary_id=summary.pk)
    result = summary.result or {}
    report = result.get("expert_analysis") or {}
    return render(
        request,
        "quality/review.html",
        {
            **admin.site.each_context(request),
            "title": f"Проверка сводки {summary.pk}",
            "summary": summary,
            "report_html": report.get("final_report", {}).get("html", ""),
            # У черновой сводки нет готового документа: эксперт читает её выводы.
            "findings": result.get("risks", []) + result.get("opportunities", []),
            "offers": result.get("offers", []),
            "log": model_calls(report.get("trace", [])),
            "dialogue": summary.messages.exclude(run__status__in=UNANSWERED),
            "feedback": [
                {"item": item, "answer": plain_text(item.message.text) if item.message else ""}
                for item in summary.feedback.select_related("message")
            ],
            "other_reviews": summary.expert_reviews.exclude(reviewer=request.user),
            "form": form,
        },
    )


class MetricsView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        parameters=[OpenApiParameter("days", int, description="Период: 1, 7 или 30 дней")],
        responses={200: OpenApiResponse(description="Группы метрик, проблемные метрики, дни")},
    )
    def get(self, request):
        """Метрики качества за период — для внешнего мониторинга и алертов."""
        return Response(payload(collect_quality(timezone.now(), period(request))))


def payload(report: QualityReport) -> dict:
    return {
        "since": report.since,
        "until": report.until,
        "alerts": [metric.key for metric in report.alerts],
        "groups": [
            {
                "title": group.title,
                "metrics": [
                    {
                        "key": metric.key,
                        "title": metric.title,
                        "value": metric.value,
                        "unit": metric.unit,
                        "target": metric.target,
                        "lower_is_better": metric.lower_is_better,
                        "status": metric.status,
                    }
                    for metric in group.metrics
                ],
            }
            for group in report.groups
        ],
        "days": [
            {
                "date": day.day,
                "completed": day.completed,
                "partial": day.partial,
                "failed": day.failed,
            }
            for day in report.days
        ],
        "reasons": [{"reason": reason, "count": count} for reason, count in report.reasons],
    }


def present(metric: Metric) -> dict:
    icon, label = STATUSES[metric.status]
    return {
        "title": metric.title,
        "value": format_value(metric.value, metric.unit),
        "target": format_target(metric),
        "status": metric.status,
        "status_icon": icon,
        "status_label": label,
        "hint": metric.hint,
    }


def plain_text(text: str) -> str:
    """Ответ агента одной строкой: без заголовков «## …» и маркеров списка."""
    lines = (re.sub(r"^(#+|-)\s+", "", line.strip()) for line in text.splitlines())
    return " ".join(line for line in lines if line)


def chart(days: tuple[Day, ...]) -> list[dict]:
    """Столбцы по дням снизу вверх: полные, с ограничениями, сбой. Высота — от пикового дня."""
    peak = max((day.completed + day.partial + day.failed for day in days), default=0) or 1
    return [
        {
            "day": day.day,
            "label": index % LABEL_EVERY_DAYS == 0 or index == len(days) - 1,
            "total": day.completed + day.partial + day.failed,
            "parts": [
                (kind, label, count, round(100 * count / peak))
                for kind, label, count in (
                    ("completed", "полные", day.completed),
                    ("partial", "с ограничениями", day.partial),
                    ("failed", "сбой", day.failed),
                )
                if count
            ],
        }
        for index, day in enumerate(days)
    ]


def review_queue(summaries) -> list[dict]:
    """Что эксперту прочитать первым: сводки с жалобой клиента, потом неполные, потом новые."""
    unreviewed = summaries.filter(expert_reviews__isnull=True)
    # Жалобы выбираем отдельно: среди сотен новых сводок старая жалоба не должна потеряться.
    complained = list(
        unreviewed.filter(feedback__verdict=Feedback.Verdict.NOT_USEFUL).distinct()[:QUEUE_SIZE]
    )
    partial, sample = [], []
    for summary in unreviewed.exclude(pk__in=[s.pk for s in complained])[:QUEUE_CANDIDATES]:
        report = summary.result.get("expert_analysis") or {}
        (sample if report.get("status") == "completed" else partial).append(summary)
    rows = (
        [{"summary": s, "reason": "Жалоба клиента"} for s in complained]
        + [{"summary": s, "reason": "Анализ с ограничениями"} for s in partial]
        + [{"summary": s, "reason": "Выборочная проверка"} for s in sample]
    )
    return rows[:QUEUE_SIZE]

from datetime import UTC, datetime, timedelta

import pytest
from django.utils import timezone

from apps.quality.metrics import Day, collect_quality, format_value
from apps.quality.models import ExpertReview
from apps.quality.tests.factories import expert_report, summary_with_run
from apps.summaries.models import Feedback, Message, Run

pytestmark = pytest.mark.django_db


def values(report) -> dict:
    return {metric.key: metric.value for group in report.groups for metric in group.metrics}


def test_metrics_are_counted_from_saved_reports_runs_and_ratings(django_user_model, monkeypatch):
    now = datetime(2026, 12, 11, 12, tzinfo=UTC)
    monkeypatch.setattr(timezone, "now", lambda: now)
    client = django_user_model.objects.create_user(username="client")
    expert = django_user_model.objects.create_user(username="expert", is_staff=True)
    # Две компании: у первой одно событие о ставке, у второй то же событие и своё отраслевое.
    shared = summary_with_run(client, "U_1", expert_report("c1", "macro:key_rate"), minutes=4)
    second = expert_report("c1", "macro:key_rate")
    second["sources"].append(
        {
            **second["sources"][0],
            "source_id": "a2",
            "cluster_id": "c2",
            "matched_by": ["industry:it"],
        }
    )
    second["trace"][2]["assessments"][0]["inference"]["supported"] = False
    second["trace"].append({"role": "strategist", "error": "gateway_unavailable", "usage": {}})
    own = summary_with_run(client, "U_2", second, minutes=8)
    summary_with_run(client, "U_3", None, status=Run.Status.FAILED)
    answer = Message.objects.create(summary=shared, author="assistant", text="Ставка не менялась.")
    Feedback.objects.create(user=client, summary=shared, verdict="useful")
    Feedback.objects.create(user=client, summary=own, verdict="not_useful", reasons=["stale"])
    Feedback.objects.create(
        user=client,
        summary=shared,
        message=answer,
        verdict="not_useful",
        reasons=["stale", "wrong_facts"],
    )
    ExpertReview.objects.create(
        summary=own, reviewer=expert, facts_correct=False, relevant=True, actionable=True, score=3
    )

    report = collect_quality(now + timedelta(minutes=10), days=7)

    metrics = values(report)
    # Во второй сводке сорвался этап стратега, и одна статья не дала фактов.
    assert metrics["completed_share"] == 0.5
    assert metrics["publications_used_share"] == pytest.approx(2 / 3)
    assert metrics["cards_with_profile_share"] == 1
    assert metrics["own_topics_share"] == pytest.approx(1 / 3)
    # У первой компании все события общие, у второй своё — одно из двух.
    assert metrics["unique_events_share"] == 0.25
    assert metrics["review_rejected_share"] == 0.25
    assert metrics["summary_success_share"] == pytest.approx(2 / 3)
    assert metrics["summary_p95_seconds"] == 8 * 60
    assert metrics["summary_useful_share"] == 0.5
    assert metrics["answer_useful_share"] == 0
    assert metrics["rated_share"] == 1
    assert metrics["reviewed_share"] == 0.5
    assert metrics["facts_correct_share"] == 0
    assert metrics["bank_view_correct_share"] is None
    assert metrics["expert_score"] == 3
    assert report.reasons == (("Старые новости", 2), ("Неверные факты или цифры", 1))
    assert {"completed_share", "facts_correct_share"} <= {m.key for m in report.alerts}
    assert report.days[-1] == Day(now.date(), completed=1, partial=1, failed=1)


def test_period_without_summaries_has_no_data_and_no_alerts():
    report = collect_quality(timezone.now(), days=1)

    assert {metric.status for group in report.groups for metric in group.metrics} == {"no_data"}
    assert report.alerts == []
    assert len(report.days) == 2


@pytest.mark.parametrize(
    ("value", "unit", "text"),
    [
        (0.875, "share", "88%"),
        (250, "seconds", "4 мин 10 с"),
        (45, "seconds", "45 с"),
        (600, "seconds", "10 мин"),
        (120_400, "tokens", "120 тыс."),
        (4.3, "score", "4,3 из 5"),
        (3.0, "count", "3"),
        (3.4, "count", "3,4"),
        (None, "share", "—"),
    ],
)
def test_values_are_written_the_way_people_read_them(value, unit, text):
    assert format_value(value, unit) == text

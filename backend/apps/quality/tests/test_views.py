import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client
from rest_framework.test import APIClient

from apps.quality import views
from apps.quality.models import ExpertReview
from apps.quality.tests.factories import expert_report, summary_with_run
from apps.quality.trace import model_calls
from apps.summaries.models import Feedback, Run, Summary

pytestmark = pytest.mark.django_db


@pytest.fixture
def staff(django_user_model):
    return django_user_model.objects.create_user(
        username="bank-expert", password="x" * 12, is_staff=True
    )


@pytest.fixture
def staff_client(staff):
    client = Client()
    client.force_login(staff)
    return client


@pytest.fixture
def summary(django_user_model):
    owner = django_user_model.objects.create_user(username="client")
    return summary_with_run(owner, "U_1", expert_report("c1", "macro:key_rate"))


def test_dashboard_is_only_for_bank_staff(client, staff_client, summary):
    assert client.get("/admin/monitoring/").status_code == 302

    page = staff_client.get("/admin/monitoring/?days=30").content.decode()

    assert "Сводки без пропущенных шагов" in page
    assert 'href="?days=30" aria-current="page"' in page
    assert f"/admin/monitoring/summaries/{summary.pk}/" in page
    assert "/admin/monitoring/" in staff_client.get("/admin/").content.decode()


def test_expert_reads_the_summary_and_corrects_own_review(staff_client, summary):
    url = f"/admin/monitoring/summaries/{summary.pk}/"
    page = staff_client.get(url).content.decode()
    form = {"facts_correct": "on", "relevant": "on", "bank_view_correct": "unknown", "score": "4"}

    first = staff_client.post(url, form)
    staff_client.post(url, {**form, "score": "2", "comment": "Не та ставка"})

    # Документ агента показан в песочнице: его разметка не попадает в страницу админки.
    assert '<iframe class="quality-report-frame" title="Текст сводки" sandbox srcdoc="' in page
    assert first.status_code == 302
    review = ExpertReview.objects.get()
    assert (review.score, review.comment) == (2, "Не та ставка")
    assert review.actionable is False
    assert review.bank_view_correct is None


def test_complaint_reaches_the_expert_queue_even_behind_many_newer_summaries(
    django_user_model, monkeypatch
):
    owner = django_user_model.objects.create_user(username="client")
    old = summary_with_run(owner, "U_1", expert_report("c1", "macro:key_rate"))
    Feedback.objects.create(user=owner, summary=old, verdict="not_useful", reasons=["stale"])
    newer = [summary_with_run(owner, "U_2", expert_report("c2", "industry:it")) for _ in range(2)]
    monkeypatch.setattr(views, "QUEUE_CANDIDATES", 1)

    queue = views.review_queue(Summary.objects.all())

    assert [(row["summary"], row["reason"]) for row in queue] == [
        (old, "Жалоба клиента"),
        (newer[1], "Выборочная проверка"),
    ]


def test_metrics_api_is_for_admins(api_client, staff):
    admin_api = APIClient()
    admin_api.force_authenticate(staff)

    response = admin_api.get("/api/v1/quality/metrics/?days=1")

    assert api_client.get("/api/v1/quality/metrics/").status_code == 403
    assert [group["title"] for group in response.json()["groups"]] == [
        "Контент",
        "Персонализация",
        "ИИ-агент",
        "Отзывы клиентов",
        "Оценки экспертов",
    ]


def test_report_command_fails_on_a_metric_below_target(django_user_model, capsys):
    owner = django_user_model.objects.create_user(username="client")
    summary_with_run(owner, "U_1", None, status=Run.Status.FAILED)

    call_command("quality_report", "--days", "1")
    with pytest.raises(CommandError, match="Метрик ниже цели"):
        call_command("quality_report", "--fail-on-alert")

    assert "! Сводки без сбоя: 0% (цель ≥ 95%)" in capsys.readouterr().out


def test_review_page_shows_every_model_call_of_the_agent(staff_client, summary):
    page = staff_client.get(f"/admin/monitoring/summaries/{summary.pk}/").content.decode()

    assert "Журнал вызовов модели" in page
    assert "Эксперт по событию" in page
    assert "Ревьюер стратегии" in page


def test_model_calls_count_tokens_and_hide_recovered_failures():
    log = model_calls(
        [
            {"role": "bank_search"},
            {
                "role": "news_expert",
                "model": "z-ai/glm-5.3-flash",
                "prompt_version": "v1",
                "prompt_sha256": "bb505098d8db4a96ba1c31e9",
                "card_ids": ["I1"],
                "usage": {"prompt_tokens": 19633, "completion_tokens": 1045},
                "duration_ms": 16312,
                "error": "stage_incomplete",
                "recovered": True,
            },
            {"role": "strategist", "model": "m", "error": "gateway_unavailable"},
        ]
    )

    expert, strategist = log.calls
    assert (expert.role, expert.prompt, expert.cards) == (
        "Эксперт по событию",
        "v1 · bb505098d8db",
        "I1",
    )
    assert (expert.seconds, expert.failed, strategist.failed) == (16.3, False, True)
    assert log.total_tokens == 20678

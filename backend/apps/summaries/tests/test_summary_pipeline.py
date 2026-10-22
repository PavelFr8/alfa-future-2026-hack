import uuid

import pytest

from apps.accounts.models import ClientAccount, Role
from apps.news.models import Article
from apps.news.tests.fakes import InlineExecutor, StalledExecutor
from apps.summaries.application.answer_pipeline import AnswerPipeline
from apps.summaries.application.runs import RunService, snapshot
from apps.summaries.application.summary_pipeline import SummaryPipeline
from apps.summaries.container import build_runner
from apps.summaries.infrastructure.draft_agent import DraftAgent
from apps.summaries.models import Run, Summary

pytestmark = pytest.mark.django_db

PLAN = ["profile", "topics", "news", "events", "reading", "impact", "findings", "check"]


def start(runner, user) -> Run:
    run = runner.start_summary(user, uuid.uuid4())
    run.refresh_from_db()
    return run


def kinds(run: Run) -> list[str]:
    return list(run.events.order_by("seq").values_list("kind", flat=True))


def steps(run: Run) -> dict[str, dict]:
    return {step["id"]: step for step in snapshot(run)["steps"]}


def result_of(run: Run) -> dict:
    return Summary.objects.get(pk=run.summary_id).result


def test_summary_goes_through_every_step_and_ends_with_result(runner, client_user, company_news):
    run = start(runner, client_user)

    started = run.events.get(kind="started").data
    assert [step["id"] for step in started["plan"]] == PLAN
    assert kinds(run)[-1] == "result"
    assert list(steps(run)) == PLAN
    assert steps(run)["news"]["title"] == "Найдено 5 статей в 5 изданиях"
    assert steps(run)["news"]["outlets_total"] == 5
    assert steps(run)["events"]["title"] == "Отобрано 4 события из 4"
    assert all("duration_ms" in step for step in steps(run).values())
    assert run.status == Run.Status.DONE


def test_every_claim_points_to_a_real_article(runner, client_user, company_news):
    result = result_of(start(runner, client_user))

    source_ids = {source["id"] for source in result["sources"]}
    assert source_ids <= set(Article.objects.values_list("pk", flat=True))
    event_ids = {event["id"] for event in result["events"]}
    for event in result["events"]:
        assert set(event["article_ids"]) <= source_ids
    for section in ("highlights", "risks", "opportunities", "actions"):
        for item in result[section]:
            assert set(item["event_ids"]) <= event_ids
    assert steps(Run.objects.get())["check"]["title"].startswith("Подтверждено")


def test_result_is_written_for_the_clients_company_and_role(runner, client_user, company_news):
    result = result_of(start(runner, client_user))

    assert result["title"] == "Оптовая торговля напитками: 2 риска и 1 возможность"
    assert result["audience"] == {"role": "cfo", "title": "Финансовый директор"}
    assert result["generator"] == "draft"
    assert result["stats"]["articles"] == 5
    assert "Стоимость заёмных денег" in {risk["title"] for risk in result["risks"]}
    assert [o["title"] for o in result["opportunities"]] == ["Торговля: Грузия"]


def test_reading_step_counts_downloaded_texts(runner, client_user, company_news, key_rate_texts):
    run = start(runner, client_user)

    assert steps(run)["reading"]["status"] == "done"
    assert steps(run)["reading"]["title"] == "Прочитана 1 статья из 4"


def test_missing_texts_make_reading_a_warning_not_a_failure(runner, client_user, company_news):
    run = start(runner, client_user)

    assert steps(run)["reading"]["status"] == "warning"
    assert run.status == Run.Status.DONE


def test_topic_that_did_not_load_makes_news_step_a_warning(
    runner, client_user, company_news, source
):
    source.failing_queries.add(company_news["region:moskva"])

    run = start(runner, client_user)

    assert steps(run)["news"]["status"] == "warning"
    assert steps(run)["news"]["detail"] == "1 тема не успела загрузиться"


def test_no_news_stops_at_news_step_with_clear_error(runner, client_user):
    run = start(runner, client_user)

    assert kinds(run)[-1] == "error"
    assert steps(run)["news"]["status"] == "error"
    assert run.events.get(kind="error").data["message"].startswith("Не нашлось новостей")
    assert run.status == Run.Status.FAILED


def test_company_missing_from_dataset_stops_at_profile(runner, django_user_model, news):
    user = django_user_model.objects.create_user(username="ghost", password="x" * 12)
    ClientAccount.objects.create(user=user, company_id="U_404", company_title="—", role=Role.CEO)

    run = start(runner, user)

    assert steps(run)["profile"]["status"] == "error"
    assert run.status == Run.Status.FAILED


def test_cancelled_run_stops_before_the_next_step(news, client_user, company_news):
    runs = StalledExecutor()
    service = build_runner(
        parser=news, agent=DraftAgent(), executor=runs, step_executor=InlineExecutor()
    )
    run = service.start_summary(client_user, uuid.uuid4())

    assert service.cancel(run) is True
    runs.run_all()

    assert kinds(run) == ["started", "cancelled"]
    assert service.cancel(run) is False


class CancelledAtTheFinish:
    """Конвейер, который отменяют, когда результат уже готов."""

    def __init__(self, pipeline) -> None:
        self._pipeline = pipeline

    def plan(self) -> list[dict]:
        return self._pipeline.plan()

    def run(self, run: Run, progress) -> dict:
        result = self._pipeline.run(run, progress)
        Run.objects.filter(pk=run.pk).update(status=Run.Status.CANCELLED)
        return result


def test_ready_result_wins_over_a_late_cancel(news, client_user, company_news):
    agent = DraftAgent()
    pipeline = SummaryPipeline(parser=news, agent=agent, executor=InlineExecutor())
    service = RunService(
        summaries=CancelledAtTheFinish(pipeline),
        answers=AnswerPipeline(parser=news, agent=agent),
        executor=InlineExecutor(),
    )

    run = start(service, client_user)

    assert kinds(run)[-1] == "result"
    assert run.status == Run.Status.DONE


def test_run_closed_while_waiting_in_queue_is_not_executed(news, client_user, company_news):
    runs = StalledExecutor()
    service = build_runner(
        parser=news, agent=DraftAgent(), executor=runs, step_executor=InlineExecutor()
    )
    run = service.start_summary(client_user, uuid.uuid4())
    Run.objects.filter(pk=run.pk).update(status=Run.Status.FAILED)

    runs.run_all()

    assert kinds(run) == ["started"]


def test_failed_run_keeps_its_error_for_history(runner, client_user):
    run = start(runner, client_user)

    assert snapshot(run)["error"].startswith("Не нашлось новостей")


def test_same_request_id_returns_the_same_run(runner, client_user, company_news):
    request_id = uuid.uuid4()

    first = runner.start_summary(client_user, request_id)
    second = runner.start_summary(client_user, request_id)

    assert first.pk == second.pk
    assert Summary.objects.count() == 1

import uuid
from types import SimpleNamespace

import pytest

from apps.accounts.models import ClientAccount, Role
from apps.news import container
from apps.news.config import ParserSettings
from apps.news.models import Article
from apps.news.tests.fakes import InlineExecutor, StalledExecutor, raw_article
from apps.summaries.application import summary_pipeline
from apps.summaries.application.answer_pipeline import AnswerPipeline
from apps.summaries.application.brief import BriefTopic
from apps.summaries.application.runs import RunQueue, RunService, snapshot
from apps.summaries.application.summary_pipeline import SummaryPipeline, pick_events
from apps.summaries.container import build_runner
from apps.summaries.infrastructure.draft_agent import DraftAgent
from apps.summaries.models import Run, Summary
from apps.summaries.tests.conftest import inline_queue, topic_queries

pytestmark = pytest.mark.django_db

STEPS = ["profile", "topics", "news", "events", "reading", "impact", "findings", "check"]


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

    assert kinds(run)[0] == "started"
    assert kinds(run)[-1] == "result"
    assert list(steps(run)) == STEPS
    assert steps(run)["news"]["title"] == "Найдено 5 статей в 5 изданиях"
    assert steps(run)["news"]["outlets_total"] == 5
    assert steps(run)["events"]["title"] == "Отобрано 4 события из 4"
    assert all("duration_ms" in step for step in steps(run).values())
    assert run.status == Run.Status.DONE


def test_summary_carries_numbers_for_charts(runner, client_user, company_news):
    result = result_of(start(runner, client_user))
    coverage = result["coverage"]

    by_day = {day["date"]: day["articles"] for day in coverage["by_day"]}
    assert coverage["by_day"][0]["date"] == result["period"]["from"]
    assert coverage["by_day"][-1]["date"] == result["period"]["to"]
    assert by_day["2026-10-20"] == 2
    assert by_day["2026-10-21"] == 0
    assert sum(by_day.values()) == result["stats"]["articles"]

    assert len(coverage["by_topic"]) == result["stats"]["topics"]
    key_rate = next(topic for topic in coverage["by_topic"] if topic["id"] == "macro:key_rate")
    assert key_rate["articles"] == 2
    assert key_rate["stories"] == 1  # две статьи про одно повышение ставки — один сюжет
    assert [outlet["articles"] for outlet in coverage["by_outlet"]] == [1, 1, 1, 1, 1]
    assert coverage["complete_from"] is None


def test_charts_mark_days_cut_off_by_search_depth(runner, client_user, source, sample_companies):
    """Источник отдаёт на запрос не больше 200 статей. Самая обсуждаемая тема не достаёт
    до начала периода, и дни до её первой статьи на графике — неполные."""
    query = topic_queries("U_1")["macro:key_rate"]
    source.articles[query] = [
        raw_article(f"Ставка, выпуск {n}", days_ago=n / 20, link=f"https://news.example/rate/{n}")
        for n in range(200)
    ]

    coverage = result_of(start(runner, client_user))["coverage"]

    # Самая старая статья: 21.10 12:00 UTC минус 9,95 дня — это 11 октября по Москве.
    assert coverage["complete_from"] == "2026-10-11"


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


def test_topics_still_searched_but_with_articles_do_not_spoil_the_news_step(
    clock, source, fetcher, client_user, company_news, monkeypatch
):
    monkeypatch.setattr(summary_pipeline, "NEWS_BUDGET_SECONDS", 0.01)
    start(runner_on(news_parser(source, fetcher, clock, InlineExecutor())), client_user)
    clock.advance(hours=2)  # темы устарели, но статьи по ним уже есть

    stalled = news_parser(source, fetcher, clock, StalledExecutor())
    run = start(runner_on(stalled), client_user)

    assert steps(run)["news"]["status"] == "done"
    assert "поиск ещё идёт" in steps(run)["news"]["detail"]


def news_parser(source, fetcher, clock, executor):
    settings = ParserSettings(search_budget_seconds=0.01)
    return container.build_parser(
        source=source, fetcher=fetcher, clock=clock, settings=settings, executor=executor
    )


def runner_on(parser):
    return build_runner(
        parser=parser,
        agent=DraftAgent(),
        summary_queue=inline_queue(),
        answer_queue=inline_queue(),
        step_executor=InlineExecutor(),
    )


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


def stalled_runner(news, runs: StalledExecutor):
    """Сервис, у которого сводки встают в очередь и ждут, пока тест их не запустит."""
    return build_runner(
        parser=news,
        agent=DraftAgent(),
        summary_queue=RunQueue(runs, slots=1, announcer=InlineExecutor()),
        answer_queue=inline_queue(),
        step_executor=InlineExecutor(),
    )


def test_cancelled_run_stops_before_the_next_step(news, client_user, company_news):
    runs = StalledExecutor()
    service = stalled_runner(news, runs)
    run = service.start_summary(client_user, uuid.uuid4())

    assert service.cancel(run) is True
    runs.run_all()

    assert kinds(run) == ["started", "cancelled"]
    assert service.cancel(run) is False


class CancelledAtTheFinish:
    """Конвейер, который отменяют, когда результат уже готов."""

    def __init__(self, pipeline) -> None:
        self._pipeline = pipeline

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
        summary_queue=inline_queue(),
        answer_queue=inline_queue(),
    )

    run = start(service, client_user)

    assert kinds(run)[-1] == "result"
    assert run.status == Run.Status.DONE


def test_waiting_summaries_see_their_place_in_the_queue(news, client_user, company_news):
    runs = StalledExecutor()
    service = stalled_runner(news, runs)
    first, second, third = (service.start_summary(client_user, uuid.uuid4()) for _ in range(3))

    assert "queue" not in steps(first)
    assert steps(second)["queue"]["detail"] == "ваша очередь следующая"
    assert steps(third)["queue"]["detail"] == "перед вами 1 запрос"

    runs.run_all()

    assert steps(second)["queue"]["status"] == "done"
    assert kinds(third)[-1] == "result"


def test_run_closed_while_waiting_in_queue_is_not_executed(news, client_user, company_news):
    runs = StalledExecutor()
    service = stalled_runner(news, runs)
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


def test_one_loud_topic_does_not_take_every_place_in_the_summary():
    rate = BriefTopic("macro:key_rate", "Ключевая ставка ЦБ", "macro", 0.9, ())
    china = BriefTopic("trade:kitay", "Китай", "trade", 0.8, ())
    stories = [
        SimpleNamespace(id=f"rate{i}", topic_ids=(rate.id,), cluster_id=f"r{i}") for i in range(6)
    ]
    stories.append(SimpleNamespace(id="china", topic_ids=(china.id,), cluster_id="c"))

    chosen = pick_events(stories, (rate, china), limit=5)

    assert [story.id for story in chosen] == ["rate0", "rate1", "rate2", "rate3", "china"]
    # Когда других тем нет, свободные места снова занимает самая важная тема.
    assert len(pick_events(stories, (rate, china), limit=7)) == 7

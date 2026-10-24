import pytest

from apps.companies.models import Company
from apps.companies.services import get_profile
from apps.news import container
from apps.news.application.refresh import RefreshStatus
from apps.news.application.warmup import build_warmup_plan
from apps.news.config import ParserSettings
from apps.news.domain.catalog import MACRO_TOPICS, derive_topics, topic_by_id
from apps.news.models import Article

from .fakes import CrashingSource, InlineExecutor, raw_article

pytestmark = pytest.mark.django_db


def test_plan_covers_every_topic_of_every_company_most_needed_first(sample_companies):
    plan = [topic.id for topic in build_warmup_plan()]

    assert plan[: len(MACRO_TOPICS)] == list(MACRO_TOPICS)
    for company_id in Company.objects.values_list("pk", flat=True):
        assert {match.spec.id for match in derive_topics(get_profile(company_id))} <= set(plan)
    assert plan.index("trade:azerbaydzhan") < plan.index("trade:gruziya")


def test_plan_can_be_cut_to_the_most_needed_topics(sample_companies):
    assert [topic.id for topic in build_warmup_plan(limit=2)] == list(MACRO_TOPICS)[:2]


def test_warmup_waits_while_the_main_source_is_down(news, source):
    report = news.warmup.run([topic_by_id("macro:key_rate")], paused=lambda: True)

    assert report.stopped is True
    assert report.outcomes == ()
    assert source.calls == []


def test_warmup_loads_topics_and_queues_their_newest_articles(news, source):
    source.articles["ключевая ставка ЦБ"] = [
        raw_article("Ставка ЦБ: новость один", days_ago=3),
        raw_article("Ставка ЦБ: новость два", days_ago=2),
        raw_article("Ставка ЦБ: новость три", days_ago=1),
    ]

    report = news.warmup.run([topic_by_id("macro:key_rate")], enrich_per_topic=2)

    assert report.queued_for_text == 2
    queued = Article.objects.filter(enrich_priority__gt=0).values_list("title", flat=True)
    assert set(queued) == {"Ставка ЦБ: новость два", "Ставка ЦБ: новость три"}


def test_warmup_does_not_reload_fresh_topics(news, source):
    plan = [topic_by_id("macro:key_rate")]

    news.warmup.run(plan)
    news.warmup.run(plan)

    assert len(source.calls) == 1


def test_warmup_survives_a_topic_that_crashes(db, clock, fetcher):
    parser = container.build_parser(
        source=CrashingSource(),
        fetcher=fetcher,
        clock=clock,
        settings=ParserSettings(),
        executor=InlineExecutor(),
    )

    report = parser.warmup.run([topic_by_id("macro:key_rate"), topic_by_id("macro:inflation")])

    assert [outcome.status for outcome in report.outcomes] == [
        RefreshStatus.FAILED,
        RefreshStatus.FAILED,
    ]
    assert "парсер ленты упал" in report.outcomes[0].error

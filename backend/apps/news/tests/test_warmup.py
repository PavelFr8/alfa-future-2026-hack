import pytest

from apps.news import container
from apps.news.application.refresh import RefreshStatus
from apps.news.application.warmup import build_warmup_plan
from apps.news.config import ParserSettings
from apps.news.domain.catalog import MACRO_TOPICS, topic_by_id
from apps.news.models import Article

from .fakes import CrashingSource, InlineExecutor, raw_article

pytestmark = pytest.mark.django_db


def test_plan_is_built_from_data_macro_industries_and_trade_countries(sample_companies):
    plan = [topic.id for topic in build_warmup_plan(industries=3, countries=2)]

    assert set(MACRO_TOPICS) <= set(plan)
    industries = [topic_id for topic_id in plan if topic_id.startswith("industry:")]
    assert industries == ["industry:wholesale_food", "industry:trucking", "industry:construction"]
    trade = [topic_id for topic_id in plan if topic_id.startswith("trade:")]
    assert trade == ["trade:azerbaydzhan", "trade:gruziya"]


def test_warmup_loads_topics_and_queues_their_newest_articles(news, source):
    source.articles["ключевая ставка ЦБ"] = [
        raw_article("Новость один", days_ago=3),
        raw_article("Новость два", days_ago=2),
        raw_article("Новость три", days_ago=1),
    ]

    report = news.warmup.run([topic_by_id("macro:key_rate")], enrich_per_topic=2)

    assert report.queued_for_text == 2
    queued = Article.objects.filter(enrich_priority__gt=0).values_list("title", flat=True)
    assert set(queued) == {"Новость два", "Новость три"}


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

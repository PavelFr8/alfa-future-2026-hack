from datetime import timedelta

import pytest

from apps.news.application.loading import TopicLoader
from apps.news.application.refresh import TopicRefresher
from apps.news.config import ParserSettings
from apps.news.domain.catalog import topic_by_id
from apps.news.models import Topic

from .fakes import InlineExecutor, StalledExecutor, raw_article

pytestmark = pytest.mark.django_db

KEY_RATE = topic_by_id("macro:key_rate")
INFLATION = topic_by_id("macro:inflation")


def loader(source, clock, executor=None, sleep=lambda seconds: None) -> TopicLoader:
    settings = ParserSettings()
    refresher = TopicRefresher(source, clock, settings)
    return TopicLoader(
        refresher, executor or InlineExecutor(), clock, settings.topic_ttl, sleep=sleep
    )


def topic_loaded_elsewhere(clock) -> Topic:
    return Topic.objects.create(
        id="macro:key_rate",
        kind="macro",
        title="Ключевая ставка ЦБ",
        queries=["ключевая ставка ЦБ"],
        refreshing_until=clock.now() + timedelta(minutes=1),
    )


def test_topics_are_loaded_and_progress_is_reported(source, clock):
    source.articles["ключевая ставка ЦБ"] = [raw_article("ЦБ сохранил ставку")]
    progress = []

    report = loader(source, clock).load([KEY_RATE, INFLATION], 5, on_progress=progress.append)

    assert report.pending == frozenset()
    assert report.failed == frozenset()
    assert progress[-1] == 2
    assert Topic.objects.get(pk="macro:key_rate").fetched_at == clock.now()


def test_topic_that_failed_to_load_is_reported(source, clock):
    source.failing_queries.add("ключевая ставка ЦБ")

    report = loader(source, clock).load([KEY_RATE], 5)

    assert report.failed == {"macro:key_rate"}
    assert report.pending == frozenset()


def test_topics_that_do_not_finish_in_time_keep_loading_in_the_background(source, clock):
    report = loader(source, clock, executor=StalledExecutor()).load([KEY_RATE, INFLATION], 0.01)

    assert report.pending == {"macro:key_rate", "macro:inflation"}


def test_topic_loaded_by_another_request_is_awaited_not_loaded_twice(source, clock):
    topic_loaded_elsewhere(clock)

    def other_request_finishes(seconds: float) -> None:
        Topic.objects.filter(pk="macro:key_rate").update(
            fetched_at=clock.now(), refreshing_until=None
        )

    progress = []
    report = loader(source, clock, sleep=other_request_finishes).load(
        [KEY_RATE], 5, on_progress=progress.append
    )

    assert report.pending == frozenset()
    assert source.calls == []
    assert progress == [0, 1]


def test_topic_another_request_failed_to_load_is_reported_failed(source, clock):
    topic_loaded_elsewhere(clock)

    def other_request_gives_up(seconds: float) -> None:
        Topic.objects.filter(pk="macro:key_rate").update(
            refreshing_until=None, last_error="источник недоступен"
        )

    report = loader(source, clock, sleep=other_request_gives_up).load([KEY_RATE], 5)

    assert report.failed == {"macro:key_rate"}
    assert report.pending == frozenset()


def test_the_same_topic_asked_twice_is_counted_once(source, clock):
    progress = []

    loader(source, clock).load([KEY_RATE, KEY_RATE], 5, on_progress=progress.append)

    assert progress[-1] == 1
    assert len(source.calls) == 1

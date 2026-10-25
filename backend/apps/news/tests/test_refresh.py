from collections.abc import Iterator
from datetime import date, timedelta

import pytest

from apps.news.application.refresh import RefreshStatus, TopicRefresher
from apps.news.config import ParserSettings
from apps.news.domain.articles import RawArticle
from apps.news.domain.catalog import topic_by_id
from apps.news.models import Article, Topic

from .fakes import CrashingSource, raw_article

pytestmark = pytest.mark.django_db

KEY_RATE = topic_by_id("macro:key_rate")
CREDIT = topic_by_id("macro:credit")
CONSTRUCTION = topic_by_id("industry:construction")


def test_first_refresh_saves_articles_for_the_last_month(news, source, clock):
    source.articles["ключевая ставка ЦБ"] = [
        raw_article("ЦБ сохранил ключевую ставку 14%"),
        raw_article("Банк России оставил ставку без изменений"),
    ]

    outcome = news.refresher.refresh(KEY_RATE)

    assert outcome.status is RefreshStatus.REFRESHED
    assert outcome.new_articles == 2
    topic = Topic.objects.get(pk="macro:key_rate")
    assert topic.fetched_at == clock.now()
    assert topic.refreshing_until is None
    assert Article.objects.filter(topics=topic).count() == 2
    assert source.calls == [("ключевая ставка ЦБ", date(2026, 9, 21), date(2026, 10, 21))]


class PagedSource:
    """Перед второй страницей смотрит, что из первой уже лежит в базе."""

    def __init__(self) -> None:
        self.saved_before_second_page: list[str] = []

    def pages(self, query: str, date_from: date, date_to: date) -> Iterator[list[RawArticle]]:
        yield [raw_article("ЦБ сохранил ставку", days_ago=1)]
        self.saved_before_second_page = list(Article.objects.values_list("title", flat=True))
        yield [raw_article("ЦБ снизил ставку три недели назад", days_ago=21)]


def test_each_page_is_saved_before_the_next_one_is_requested(db, clock):
    source = PagedSource()

    outcome = TopicRefresher(source, clock, ParserSettings()).refresh(KEY_RATE)

    assert source.saved_before_second_page == ["ЦБ сохранил ставку"]
    assert outcome.new_articles == 2


def test_fresh_topic_is_not_requested_again(news, source, clock):
    news.refresher.refresh(KEY_RATE)
    clock.advance(minutes=30)

    outcome = news.refresher.refresh(KEY_RATE)

    assert outcome.status is RefreshStatus.FRESH
    assert len(source.calls) == 1


def test_stale_topic_loads_only_recent_days(news, source, clock):
    news.refresher.refresh(KEY_RATE)
    clock.advance(hours=2)

    outcome = news.refresher.refresh(KEY_RATE)

    assert outcome.status is RefreshStatus.REFRESHED
    assert source.calls[-1][1:] == (date(2026, 10, 20), date(2026, 10, 21))


def test_article_found_by_two_topics_is_stored_once(news, source):
    article = raw_article("ЦБ сохранил ключевую ставку 14%")
    source.articles["ключевая ставка ЦБ"] = [article]
    source.articles["кредиты для бизнеса ставки"] = [article]

    news.refresher.refresh(KEY_RATE)
    news.refresher.refresh(CREDIT)

    saved = Article.objects.get()
    assert set(saved.topics.values_list("id", flat=True)) == {"macro:key_rate", "macro:credit"}


def test_notes_about_one_event_become_one_story(news, source):
    source.articles["ключевая ставка ЦБ"] = [
        raw_article("ЦБ сохранил ключевую ставку 14%", days_ago=2),
        raw_article("Банк России сохранил ключевую ставку на уровне 14%", source="РБК"),
        raw_article("Набиуллина рассказала о ставке по ипотеке"),
    ]

    news.refresher.refresh(KEY_RATE)

    stories = dict(Article.objects.values_list("title", "cluster_id"))
    assert (
        stories["ЦБ сохранил ключевую ставку 14%"]
        == (stories["Банк России сохранил ключевую ставку на уровне 14%"])
    )
    other = stories["Набиуллина рассказала о ставке по ипотеке"]
    assert other != stories["ЦБ сохранил ключевую ставку 14%"]


def test_unavailable_source_is_recorded_and_topic_stays_unloaded(news, source):
    source.failing_queries.add("ключевая ставка ЦБ")

    outcome = news.refresher.refresh(KEY_RATE)

    assert outcome.status is RefreshStatus.FAILED
    topic = Topic.objects.get(pk="macro:key_rate")
    assert topic.fetched_at is None
    assert topic.refreshing_until is None
    assert "недоступен" in topic.last_error


def test_one_failed_query_does_not_lose_the_others(news, source):
    source.articles["строительство жилья"] = [raw_article("Ввод жилья вырос на 5%")]
    source.failing_queries.add("девелоперы")

    outcome = news.refresher.refresh(CONSTRUCTION)

    assert outcome.status is RefreshStatus.REFRESHED
    topic = Topic.objects.get(pk="industry:construction")
    assert topic.fetched_at is not None
    assert "девелоперы" in topic.last_error
    assert Article.objects.count() == 1


def test_topic_refreshed_by_another_process_is_skipped(news, source, clock):
    Topic.objects.create(
        id=KEY_RATE.id,
        kind=KEY_RATE.kind,
        title=KEY_RATE.title,
        queries=list(KEY_RATE.queries),
        refreshing_until=clock.now() + timedelta(minutes=1),
    )

    outcome = news.refresher.refresh(KEY_RATE)

    assert outcome.status is RefreshStatus.BUSY
    assert source.calls == []


def test_abandoned_refresh_is_taken_over(news, source, clock):
    Topic.objects.create(
        id=KEY_RATE.id,
        kind=KEY_RATE.kind,
        title=KEY_RATE.title,
        queries=list(KEY_RATE.queries),
        refreshing_until=clock.now() - timedelta(seconds=1),
    )

    outcome = news.refresher.refresh(KEY_RATE)

    assert outcome.status is RefreshStatus.REFRESHED


def test_unexpected_error_releases_topic_for_the_next_attempt(db, clock):
    refresher = TopicRefresher(CrashingSource(), clock, ParserSettings())

    with pytest.raises(RuntimeError):
        refresher.refresh(KEY_RATE)

    assert Topic.objects.get(pk="macro:key_rate").refreshing_until is None


def test_after_an_error_the_whole_period_is_reloaded(news, source, clock):
    source.articles["строительство жилья"] = [raw_article("Ввод жилья вырос на 5%")]
    source.failing_queries.add("девелоперы")
    news.refresher.refresh(CONSTRUCTION)
    source.failing_queries.clear()
    clock.advance(hours=2)

    news.refresher.refresh(CONSTRUCTION)

    assert source.calls[-1][1] == date(2026, 9, 21)
    assert Topic.objects.get(pk="industry:construction").last_error == ""


def test_summary_from_source_becomes_article_lead(news, source):
    source.articles["ключевая ставка ЦБ"] = [
        raw_article("ЦБ сохранил ставку", summary="Совет директоров сохранил ставку 14%.")
    ]

    news.refresher.refresh(KEY_RATE)

    assert Article.objects.get().lead == "Совет директоров сохранил ставку 14%."


def test_note_whose_title_is_not_about_the_topic_stays_out_of_it(news, source):
    source.articles["ключевая ставка ЦБ"] = [
        raw_article("ЦБ сохранил ключевую ставку 14%"),
        # Источник нашёл «ключевую ставку» в тексте поздравления, но заметка не про ставку.
        raw_article("Губернатор поздравил пищевиков с профессиональным праздником"),
    ]

    outcome = news.refresher.refresh(KEY_RATE)

    assert outcome.new_articles == 1
    assert list(Article.objects.values_list("title", flat=True)) == [
        "ЦБ сохранил ключевую ставку 14%"
    ]

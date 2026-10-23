from datetime import UTC, date, datetime, timedelta

import pytest

from apps.news import container
from apps.news.application.loading import TopicLoader
from apps.news.application.search import CompanyNotFound, SearchQuery, UnknownTopic
from apps.news.config import ParserSettings
from apps.news.models import Article, ToolCall, Topic

from .fakes import NOW, InlineExecutor, StalledExecutor, raw_article

pytestmark = pytest.mark.django_db


def search(news, **query):
    return news.search.search(SearchQuery(**query))


def titles(result) -> list[str]:
    return [article.title for article in result.articles]


def test_company_search_returns_news_on_its_topics_and_explains_why(news, source, sample_companies):
    source.articles["поставщики продуктов"] = [raw_article("Поставщики напитков подняли цены")]
    source.articles["ключевая ставка ЦБ"] = [raw_article("ЦБ сохранил ключевую ставку 14%")]

    result = search(news, company_id="U_1")

    assert set(titles(result)) == {
        "Поставщики напитков подняли цены",
        "ЦБ сохранил ключевую ставку 14%",
    }
    key_rate = next(article for article in result.articles if article.title.startswith("ЦБ"))
    assert key_rate.topic_ids == ("macro:key_rate",)
    assert key_rate.matched_by == ("CL_PRODUCT_LOA_MARK=1",)
    topic_ids = {topic.id for topic in result.topics}
    assert {"industry:wholesale_food", "macro:key_rate", "trade:gruziya"} <= topic_ids
    assert result.partial is False


def test_first_search_loads_topics_and_second_one_uses_cache(news, source, sample_companies, clock):
    first = search(news, company_id="U_1")
    requests_after_first = len(source.calls)
    clock.advance(minutes=20)

    second = search(news, company_id="U_1")

    assert not any(topic.from_cache for topic in first.topics)
    assert all(topic.from_cache for topic in second.topics)
    assert len(source.calls) == requests_after_first


def test_keywords_search_works_without_company(news, source):
    source.articles["сахар экспорт"] = [raw_article("Экспорт сахара вырос")]

    result = search(news, keywords=("Сахар   экспорт",))

    assert titles(result) == ["Экспорт сахара вырос"]
    assert result.topics[0].matched_by == ("keywords=сахар экспорт",)


def test_unknown_company_and_topic_are_reported(news):
    with pytest.raises(CompanyNotFound):
        search(news, company_id="U_404")
    with pytest.raises(UnknownTopic):
        search(news, topic_ids=("trade:atlantida",))


def test_one_event_from_several_outlets_is_shown_once(news, source):
    source.articles["ключевая ставка ЦБ"] = [
        raw_article("ЦБ сохранил ключевую ставку 14%", days_ago=2),
        raw_article("Банк России сохранил ключевую ставку на уровне 14%", source="РБК"),
    ]

    result = search(news, topic_ids=("macro:key_rate",))

    assert len(result.articles) == 1
    story = result.articles[0]
    assert story.source.name == "РБК"
    assert story.cluster_size == 2
    assert [outlet.name for outlet in story.also_reported_by] == ["Интерфакс"]


def test_newer_news_comes_first_and_limit_is_respected(news, source):
    source.articles["ключевая ставка ЦБ"] = [
        raw_article("Старая новость про ставку", days_ago=20),
        raw_article("Свежая новость про ставку", days_ago=0.1),
        raw_article("Банкиры ждут снижения ставки", days_ago=1),
    ]

    result = search(news, topic_ids=("macro:key_rate",), limit=2)

    assert titles(result) == ["Свежая новость про ставку", "Банкиры ждут снижения ставки"]


def test_date_filter_hides_older_news(news, source):
    source.articles["ключевая ставка ЦБ"] = [
        raw_article("ЦБ сохранил ставку десять дней назад", days_ago=10),
        raw_article("Вчера ставку обсуждали банкиры", days_ago=1),
    ]

    result = search(news, topic_ids=("macro:key_rate",), date_from=(NOW - timedelta(days=3)).date())

    assert titles(result) == ["Вчера ставку обсуждали банкиры"]


def test_topics_not_loaded_in_time_are_reported_as_pending(db, clock, source, fetcher):
    executor = StalledExecutor()
    parser = container.build_parser(
        source=source,
        fetcher=fetcher,
        clock=clock,
        settings=ParserSettings(search_budget_seconds=0.01),
        executor=executor,
    )
    source.articles["ключевая ставка ЦБ"] = [raw_article("ЦБ сохранил ключевую ставку 14%")]

    slow = parser.search.search(SearchQuery(topic_ids=("macro:key_rate",)))
    executor.run_all()
    later = parser.search.search(SearchQuery(topic_ids=("macro:key_rate",)))

    assert slow.partial is True
    assert slow.pending_topics == ("macro:key_rate",)
    assert slow.articles == ()
    assert later.partial is False
    assert titles(later) == ["ЦБ сохранил ключевую ставку 14%"]


def test_every_search_is_written_to_the_call_log(news, source):
    source.articles["ключевая ставка ЦБ"] = [raw_article("ЦБ сохранил ключевую ставку 14%")]

    result = search(news, topic_ids=("macro:key_rate",), caller="agent")

    call = ToolCall.objects.get()
    assert call.caller == "agent"
    assert call.tool == "search_news"
    assert call.params["topic_ids"] == ["macro:key_rate"]
    assert call.result_ids == [article.id for article in result.articles]


def test_found_articles_are_queued_for_text_download(news, source):
    source.articles["ключевая ставка ЦБ"] = [raw_article("ЦБ сохранил ключевую ставку 14%")]

    result = search(news, topic_ids=("macro:key_rate",))

    assert Article.objects.get(pk=result.articles[0].id).enrich_priority > 0


def test_event_main_topic_is_the_one_that_found_most_of_its_notes(news, source):
    interfax = raw_article("ЦБ сохранил ключевую ставку 14%", link="https://interfax.ru/1")
    rbc = raw_article(
        "ЦБ сохранил ключевую ставку 14% из-за инфляции", source="РБК", domain="rbc.ru"
    )
    source.articles["ключевая ставка ЦБ"] = [interfax, rbc]
    source.articles["инфляция в России"] = [rbc]

    [event] = search(news, topic_ids=("macro:inflation", "macro:key_rate")).articles

    assert event.topic_ids == ("macro:key_rate", "macro:inflation")
    assert event.topic_id == "macro:key_rate"


def test_article_text_is_returned_only_when_asked(news, source):
    source.articles["ключевая ставка ЦБ"] = [raw_article("ЦБ сохранил ключевую ставку 14%")]
    search(news, topic_ids=("macro:key_rate",))
    Article.objects.update(text="Полный текст статьи", enrich_status="done")

    without_text = search(news, topic_ids=("macro:key_rate",))
    with_text = search(news, topic_ids=("macro:key_rate",), include_text=True)

    assert without_text.articles[0].text is None
    assert with_text.articles[0].text == "Полный текст статьи"


def test_topic_still_loaded_by_another_request_is_reported_as_pending(db, source, fetcher, clock):
    Topic.objects.create(
        id="macro:key_rate",
        kind="macro",
        title="Ключевая ставка ЦБ",
        queries=["ключевая ставка ЦБ"],
        refreshing_until=clock.now() + timedelta(minutes=1),
    )
    parser = container.build_parser(
        source=source,
        fetcher=fetcher,
        clock=clock,
        settings=ParserSettings(search_budget_seconds=0.05),
        executor=InlineExecutor(),
    )

    result = search(parser, topic_ids=("macro:key_rate",))

    assert result.partial is True
    assert result.pending_topics == ("macro:key_rate",)
    assert source.calls == []


def test_topic_that_failed_to_load_makes_result_partial(news, source):
    source.failing_queries.add("ключевая ставка ЦБ")

    result = search(news, topic_ids=("macro:key_rate",))

    assert result.partial is True
    assert result.pending_topics == ()
    assert "недоступен" in result.topics[0].last_error


def test_date_filter_uses_moscow_days(news, source):
    source.articles["ключевая ставка ЦБ"] = [
        raw_article(
            "Ставка ЦБ: ночью по Москве", published_at=datetime(2026, 10, 20, 22, 30, tzinfo=UTC)
        ),
        raw_article(
            "Ставка ЦБ: вечером накануне", published_at=datetime(2026, 10, 20, 20, 0, tzinfo=UTC)
        ),
    ]

    result = search(
        news,
        topic_ids=("macro:key_rate",),
        date_from=date(2026, 10, 21),
        date_to=date(2026, 10, 21),
    )

    assert titles(result) == ["Ставка ЦБ: ночью по Москве"]


def test_a_search_can_wait_for_its_topics_longer_than_the_default(
    db, clock, source, fetcher, monkeypatch
):
    budgets = []
    real_load = TopicLoader.load

    def recording_load(loader, topics, wait_seconds, on_progress=None):
        budgets.append(wait_seconds)
        return real_load(loader, topics, wait_seconds, on_progress)

    monkeypatch.setattr(TopicLoader, "load", recording_load)
    parser = container.build_parser(
        source=source,
        fetcher=fetcher,
        clock=clock,
        settings=ParserSettings(search_budget_seconds=0.01),
        executor=StalledExecutor(),
    )

    parser.search.search(SearchQuery(topic_ids=("macro:key_rate",)))
    parser.search.search(SearchQuery(topic_ids=("macro:key_rate",), wait_seconds=0.05))

    assert budgets == [0.01, 0.05]

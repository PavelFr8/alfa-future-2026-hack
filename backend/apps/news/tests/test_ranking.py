from datetime import UTC, datetime, timedelta

from apps.news.domain.ranking import relevance_score, source_weight

NOW = datetime(2026, 10, 21, 12, 0, tzinfo=UTC)


def score(**overrides) -> float:
    params = {
        "topic_weight": 1.0,
        "published_at": NOW - timedelta(days=1),
        "now": NOW,
        "source_domains": ["interfax.ru"],
    }
    return relevance_score(**{**params, **overrides})


def test_fresh_news_ranks_higher():
    assert score(published_at=NOW - timedelta(hours=2)) > score(
        published_at=NOW - timedelta(days=10)
    )


def test_trusted_outlet_ranks_higher_than_unknown_site():
    assert score(source_domains=["interfax.ru"]) > score(source_domains=["some-blog.ru"])


def test_more_relevant_topic_ranks_higher():
    assert score(topic_weight=1.0) > score(topic_weight=0.5)


def test_story_covered_by_several_outlets_ranks_higher():
    several = ["interfax.ru", "rbc.ru", "tass.ru", "ria.ru"]
    assert score(source_domains=several) > score(source_domains=["interfax.ru"])


def test_reprints_in_one_outlet_are_not_coverage():
    assert score(source_domains=["interfax.ru"] * 5) == score(source_domains=["interfax.ru"])


def test_story_is_as_trusted_as_the_best_outlet_that_reported_it():
    assert score(source_domains=["some-blog.ru", "interfax.ru"]) > score(
        source_domains=["some-blog.ru", "other-blog.ru"]
    )


def test_story_everyone_reported_outranks_a_single_note_in_a_closer_topic():
    # Решение ЦБ в общей теме важнее заметки одного сайта о своей отрасли.
    everyone = ["interfax.ru", *(f"site{n}.ru" for n in range(32))]
    assert score(topic_weight=0.5, source_domains=everyone) > score(
        topic_weight=1.0, source_domains=["some-blog.ru"]
    )


def test_source_weight_understands_www_and_subdomains():
    assert source_weight("www.interfax.ru") == source_weight("interfax.ru")
    assert source_weight("realty.rbc.ru") == source_weight("rbc.ru")
    assert source_weight("") < source_weight("rbc.ru")

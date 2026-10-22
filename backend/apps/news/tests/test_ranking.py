from datetime import UTC, datetime, timedelta

from apps.news.domain.ranking import relevance_score, source_weight

NOW = datetime(2026, 10, 21, 12, 0, tzinfo=UTC)


def score(**overrides) -> float:
    params = {
        "topic_weight": 1.0,
        "published_at": NOW - timedelta(days=1),
        "now": NOW,
        "source_domain": "interfax.ru",
        "cluster_size": 1,
    }
    return relevance_score(**{**params, **overrides})


def test_fresh_news_ranks_higher():
    assert score(published_at=NOW - timedelta(hours=2)) > score(
        published_at=NOW - timedelta(days=10)
    )


def test_trusted_outlet_ranks_higher_than_unknown_site():
    assert score(source_domain="interfax.ru") > score(source_domain="some-blog.ru")


def test_more_relevant_topic_ranks_higher():
    assert score(topic_weight=1.0) > score(topic_weight=0.5)


def test_story_covered_by_several_outlets_ranks_higher():
    assert score(cluster_size=4) > score(cluster_size=1)


def test_source_weight_understands_www_and_subdomains():
    assert source_weight("www.interfax.ru") == source_weight("interfax.ru")
    assert source_weight("realty.rbc.ru") == source_weight("rbc.ru")
    assert source_weight("") < source_weight("rbc.ru")

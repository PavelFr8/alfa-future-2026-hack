from datetime import UTC, datetime, timedelta

from apps.news.domain.dedup import ClusterIndex, similarity, title_tokens

NOW = datetime(2026, 10, 21, 12, 0, tzinfo=UTC)


def test_title_tokens_ignore_case_short_words_and_word_endings():
    assert title_tokens("Ключевую ставку ЦБ сохранили на уровне 14%") == {
        "ключе",
        "ставк",
        "сохра",
        "уровн",
        "14%",
    }
    assert title_tokens("Ёлки") == title_tokens("елки")


def test_same_event_from_different_outlets_is_similar():
    first = title_tokens("ЦБ сохранил ключевую ставку 14%")
    second = title_tokens("Банк России сохранил ключевую ставку на уровне 14%")

    assert similarity(first, second) >= 0.5


def test_different_events_are_not_similar():
    kept = title_tokens("ЦБ сохранил ключевую ставку 14%")
    raised = title_tokens("ЦБ повысил ключевую ставку до 16%")

    assert similarity(kept, raised) < 0.5


def test_cluster_index_finds_story_published_within_three_days():
    index = ClusterIndex()
    index.add("evt_1", title_tokens("ЦБ сохранил ключевую ставку 14%"), NOW)

    same_story = title_tokens("Банк России сохранил ключевую ставку на уровне 14%")

    assert index.find(same_story, NOW + timedelta(days=2)) == "evt_1"
    assert index.find(same_story, NOW + timedelta(days=4)) is None


def test_cluster_index_ignores_titles_without_meaningful_words():
    index = ClusterIndex()
    index.add("evt_1", title_tokens("Новости"), NOW)

    assert index.find(title_tokens("и в на"), NOW) is None

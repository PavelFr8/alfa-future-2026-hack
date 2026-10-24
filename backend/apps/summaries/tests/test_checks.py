from datetime import UTC, date, datetime

from apps.summaries.application.brief import Brief, BriefArticle, BriefEvent
from apps.summaries.application.checks import keep_supported, number_citations

NOW = datetime(2026, 10, 21, 12, 0, tzinfo=UTC)


def article(article_id: str) -> BriefArticle:
    return BriefArticle(article_id, "Заголовок", "Интерфакс", "interfax.ru", "https://x.ru", NOW)


def brief_with(*events: tuple[str, tuple[str, ...]]) -> Brief:
    return Brief(
        company_id="U_1",
        company_title="Компания",
        industry="",
        region="",
        role="cfo",
        role_title="Финансовый директор",
        period_from=date(2026, 9, 21),
        period_to=date(2026, 10, 21),
        topics=(),
        events=tuple(
            BriefEvent(event_id, "Событие", "", "", NOW, (), 1.0, tuple(map(article, ids)))
            for event_id, ids in events
        ),
    )


def test_claims_without_real_sources_are_dropped():
    brief = brief_with(("evt_1", ("art_1", "art_2")))
    draft = {
        "title": "Сводка",
        "events": [
            {"id": "evt_1", "article_ids": ["art_1", "art_404"]},
            {"id": "evt_made_up", "article_ids": ["art_1"]},
        ],
        "risks": [
            {"title": "Опирается на событие", "event_ids": ["evt_1"]},
            {"title": "Ни на что не опирается", "event_ids": ["evt_made_up"]},
        ],
        "highlights": [],
    }

    checked = keep_supported(draft, brief)

    assert checked.content["events"] == [{"id": "evt_1", "article_ids": ["art_1"]}]
    assert [risk["title"] for risk in checked.content["risks"]] == ["Опирается на событие"]
    assert checked.dropped == 2
    assert checked.links == 2
    assert checked.article_ids == ("art_1",)


def test_citations_are_numbered_in_order_and_unknown_ones_removed():
    known = {"art_aa": {"id": "art_aa"}, "art_bb": {"id": "art_bb"}}

    text, sources = number_citations(
        "Ставка [art_bb], курс [art_aa], снова [art_bb] [art_ff].", known
    )

    assert text == "Ставка [1], курс [2], снова [1]."
    assert [source["id"] for source in sources] == ["art_bb", "art_aa"]


def test_numbering_citations_preserves_heading_paragraph_breaks():
    from apps.summaries.application.checks import number_citations

    text, sources = number_citations(
        "## Источники новостей\n\n[art_123]", {"art_123": {"id": "art_123"}}
    )
    assert "## Источники новостей\n\n" in text
    assert "[1]" in text
    assert len(sources) == 1

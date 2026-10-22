from apps.news.domain.articles import article_id, clean_title, make_lead


def test_article_id_ignores_tracking_parameters_and_host_case():
    assert article_id("https://news.google.com/rss/articles/CBMi123?oc=5") == article_id(
        "https://NEWS.google.com/rss/articles/CBMi123"
    )
    assert article_id("https://site.ru/a?utm_source=tg") == article_id("https://site.ru/a")


def test_article_id_keeps_meaningful_query_parameters():
    first = article_id("https://www.banki.ru/news/daytheme/?id=1")
    second = article_id("https://www.banki.ru/news/daytheme/?id=2")

    assert first != second
    assert first.startswith("art_")


def test_clean_title_removes_source_suffix_added_by_google_news():
    assert clean_title("Ставка ЦБ РФ - Интерфакс", "Интерфакс") == "Ставка ЦБ РФ"
    assert clean_title("Курс - доллар - Ведомости", "Ведомости") == "Курс - доллар"
    assert clean_title("Ставка ЦБ РФ - Интерфакс", "ТАСС") == "Ставка ЦБ РФ - Интерфакс"


def test_make_lead_takes_first_paragraph_and_cuts_on_word_boundary():
    text = "Первый абзац о ставке.\n\nВторой абзац."
    long_text = "слово " * 100

    assert make_lead(text) == "Первый абзац о ставке."
    assert make_lead(long_text, max_chars=20) == "слово слово слово…"
    assert make_lead(None) == ""

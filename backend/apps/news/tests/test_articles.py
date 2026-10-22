from apps.news.domain.articles import article_id, make_lead, strip_tracking_params


def test_article_id_ignores_tracking_parameters_and_host_case():
    assert article_id("https://SITE.ru/a?utm_source=yxnews&oc=5") == article_id("https://site.ru/a")


def test_article_id_keeps_meaningful_query_parameters():
    first = article_id("https://www.banki.ru/news/daytheme/?id=1")
    second = article_id("https://www.banki.ru/news/daytheme/?id=2")

    assert first != second
    assert first.startswith("art_")


def test_article_id_ignores_parameter_order():
    assert article_id("https://site.ru/a?b=2&a=1") == article_id("https://site.ru/a?a=1&b=2")


def test_article_id_tells_apart_links_in_cp1251():
    assert article_id("https://site.ru/find?q=%EF%F0") != article_id(
        "https://site.ru/find?q=%E0%E1"
    )


def test_strip_tracking_params_keeps_the_rest_of_the_link():
    assert (
        strip_tracking_params("https://www.interfax.ru/1?utm_source=yxnews&utm_medium=desktop")
        == "https://www.interfax.ru/1"
    )
    assert (
        strip_tracking_params("https://www.banki.ru/news/?id=5&utm_source=yxnews")
        == "https://www.banki.ru/news/?id=5"
    )


def test_strip_tracking_params_does_not_reencode_parameters():
    link = "https://site.ru/find?q=%EF%F0&page=2;full#top"

    assert strip_tracking_params(link) == link
    assert (
        strip_tracking_params("https://site.ru/find?q=%EF%F0&yclid=7#top")
        == "https://site.ru/find?q=%EF%F0#top"
    )


def test_make_lead_takes_first_paragraph_and_cuts_on_word_boundary():
    text = "Первый абзац о ставке.\n\nВторой абзац."
    long_text = "слово " * 100

    assert make_lead(text) == "Первый абзац о ставке."
    assert make_lead(long_text, max_chars=20) == "слово слово слово…"
    assert make_lead(None) == ""

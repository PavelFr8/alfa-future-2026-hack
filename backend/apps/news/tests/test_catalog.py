import pytest

from apps.companies.domain import CompanyProfile, CounterpartyLink, CounterpartyRole
from apps.news.domain.catalog import (
    INDUSTRIES,
    MACRO_TOPICS,
    catalog_industry,
    derive_topics,
    describe_reason,
    industry_topic,
    keyword_topic,
    known_topic,
    region_topic,
    topic_by_id,
    trade_topic,
)


def make_profile(**overrides) -> CompanyProfile:
    fields = {
        "id": "U_1",
        "okved_code": "46.34",
        "okved_name": "Торговля оптовая напитками",
        "region": "Москва",
        "revenue": 44_400_000_000,
        "workers": "16-100",
        "has_credit": False,
        "has_leasing": False,
        "has_factoring": False,
        "has_deposit": False,
        "has_salary_project": False,
        "has_foreign_trade": False,
        "trade_countries": (),
    }
    return CompanyProfile(**{**fields, **overrides})


def topics_of(profile: CompanyProfile) -> dict:
    return {match.spec.id: match for match in derive_topics(profile)}


def link(company_id: str, okved_code: str, amount: int) -> CounterpartyLink:
    return CounterpartyLink(company_id, CounterpartyRole.PAYEE, amount, okved_code, "")


def test_industry_topic_prefers_okved_group_over_division():
    assert industry_topic("46.34", "Торговля оптовая напитками").id == "industry:wholesale_food"
    assert industry_topic("46.90", "Торговля оптовая неспециализированная").id == (
        "industry:wholesale"
    )


def test_unknown_okved_falls_back_to_activity_name():
    topic = industry_topic("99.00", "Деятельность экстерриториальных организаций и органов")

    assert topic.id == "industry:okved-99-00"
    assert topic.title == "Деятельность экстерриториальных организаций и органов"
    assert topic.queries == ("деятельность экстерриториальных организаций органов",)


def test_every_company_gets_its_industry_and_basic_macro_topics():
    topics = topics_of(make_profile())

    assert topics["industry:wholesale_food"].matched_by == ("MAINOKVED_CODE=46.34",)
    assert {"macro:key_rate", "macro:inflation", "macro:fx_rub", "macro:taxes"} <= set(topics)
    assert "macro:credit" not in topics


def test_borrowed_money_makes_key_rate_more_important():
    plain = topics_of(make_profile())
    with_credit = topics_of(make_profile(has_credit=True, has_leasing=True))

    assert with_credit["macro:key_rate"].weight > plain["macro:key_rate"].weight
    assert with_credit["macro:key_rate"].matched_by == (
        "CL_PRODUCT_LOA_MARK=1",
        "CL_PRODUCT_LEA_MARK=1",
    )
    assert "macro:credit" in with_credit


def test_foreign_trade_adds_up_to_three_country_topics():
    profile = make_profile(
        has_foreign_trade=True,
        trade_countries=("КИТАЙ", "ЮЖНАЯ КОРЕЯ", "ОАЭ", "ТУРЦИЯ"),
    )

    topics = topics_of(profile)

    trade = {
        topic_id: m.spec.title for topic_id, m in topics.items() if topic_id.startswith("trade:")
    }
    assert trade == {
        "trade:kitay": "Китай",
        "trade:yuzhnaya-koreya": "Южная Корея",
        "trade:oae": "ОАЭ",
    }
    assert topics["trade:kitay"].matched_by == ("FTS_COUNTRY_NAME=КИТАЙ",)
    assert "macro:sanctions" in topics
    assert topics["macro:fx_rub"].matched_by == ("FTS_FLAG=1",)


def test_region_topic_uses_transliterated_id():
    topics = topics_of(make_profile(region="Республика Татарстан"))

    region = topics["region:respublika-tatarstan"]
    assert region.spec.title == "Республика Татарстан"
    assert region.matched_by == ("REGION=Республика Татарстан",)


def test_counterparty_industries_are_added_once_and_skip_own_industry():
    profile = make_profile(
        counterparties=(
            link("U_4", "49.41.2", 9_000_000),
            link("U_7", "46.31", 8_000_000),
            link("U_2", "41.20", 5_000_000),
            link("U_8", "49.41", 4_000_000),
            link("U_9", "62.01", 1_000_000),
        )
    )

    topics = topics_of(profile)

    assert topics["industry:trucking"].matched_by == ("контрагент U_4 (payee), ОКВЭД 49.41.2",)
    assert "industry:construction" in topics
    assert "industry:it" not in topics


def test_company_industry_is_the_most_important_topic():
    first = derive_topics(make_profile(has_credit=True, has_foreign_trade=True))[0]

    assert first.spec.id == "industry:wholesale_food"


def test_keyword_topic_does_not_depend_on_case_and_spaces():
    topic = keyword_topic("  Ключевая   СТАВКА ")

    assert topic == keyword_topic("ключевая ставка")
    assert topic.id.startswith("query:klyuchevaya-stavka")
    assert topic.queries == ("ключевая ставка",)


def test_topic_by_id_knows_macro_and_industry_topics():
    assert topic_by_id("macro:key_rate").title == "Ключевая ставка ЦБ"
    assert topic_by_id("industry:construction").title == "Строительство зданий"
    assert topic_by_id("trade:kitay") is None
    assert topic_by_id("nonsense") is None


@pytest.mark.parametrize(
    ("reason", "text"),
    [
        ("MAINOKVED_CODE=47.71", "Основной вид деятельности, ОКВЭД 47.71"),
        ("CL_PRODUCT_LOA_MARK=1", "Есть кредит"),
        ("FTS_FLAG=1", "Ведёт внешнюю торговлю"),
        ("FTS_COUNTRY_NAME=ЮЖНАЯ КОРЕЯ", "Внешняя торговля: Южная Корея"),
        ("AMOUNT_WORKERS_FNS_GRADATION=Более 251", "Численность персонала: более 251"),
        ("AMOUNT_WORKERS_FNS_GRADATION=101-250", "Численность персонала: 101–250"),
        ("REGION=Свердловская область", "Регион работы: Свердловская область"),
        ("все компании", "Важно для любого бизнеса"),
        ("контрагент U_107247 (payee), ОКВЭД 53.20.3", "Отрасль крупного получателя платежей"),
        ("контрагент U_58918 (payer), ОКВЭД 81.10", "Отрасль крупного плательщика"),
        (
            "наблюдаемый out поток: ОКВЭД 41, доля 0.1234 от всего потока без самопереводов",
            "Отрасль получателей платежей: 12% исходящих платежей",
        ),
        (
            "наблюдаемый in поток: ОКВЭД 46, доля 0.0040 от всего потока без самопереводов",
            "Отрасль плательщиков: меньше 1% входящих платежей",
        ),
        ("keywords=цены на медь", "Запрос: цены на медь"),
        ("что-то новое", "что-то новое"),
    ],
)
def test_describe_reason_explains_dataset_codes_in_plain_words(reason, text):
    assert describe_reason(reason) == text


def test_exposure_uses_full_denominator_and_ignores_unprofiled_bucket():
    def profile(share):
        return make_profile(
            snapshot_id="s1",
            sector_exposure=(
                {"direction": "out", "okved2": "41", "share": str(share)},
                {"direction": "out", "okved2": "__UNPROFILED__", "share": str(1 - share)},
            ),
        )

    low = topics_of(profile(0.1))
    high = topics_of(profile(0.9))
    assert low["industry:construction"].weight < high["industry:construction"].weight
    assert all("UNPROFILED" not in key for key in low)
    assert "от всего потока" in low["industry:construction"].matched_by[0]


def test_counterparty_industry_known_only_by_code_is_not_searched():
    by_payments = make_profile(
        snapshot_id="s1", sector_exposure=({"direction": "out", "okved2": "09", "share": "0.5"},)
    )
    by_links = make_profile(counterparties=(link("U_9", "99.00", 1_000_000),))

    for profile in (by_payments, by_links):
        assert [topic for topic in topics_of(profile) if topic.startswith("industry:okved")] == []


@pytest.mark.parametrize(
    ("okved_code", "topic_id"),
    [
        ("10.71.1", "industry:bakery"),
        ("10.11", "industry:food"),
        ("07.29.41", "industry:gold"),
        ("47.71", "industry:apparel_retail"),
        ("47.11", "industry:retail"),
        ("28.92", "industry:mining_machinery"),
        ("32.50", "industry:medical_devices"),
        ("90.01", "industry:performing_arts"),
    ],
)
def test_industry_is_found_by_the_most_precise_okved_key(okved_code, topic_id):
    assert industry_topic(okved_code, "").id == topic_id


def test_every_catalog_topic_knows_how_to_recognise_its_news_by_title():
    industries = [catalog_industry(okved_code) for okved_code in INDUSTRIES]
    topics = [*MACRO_TOPICS.values(), *industries]

    assert len({topic.id for topic in industries}) == len(INDUSTRIES)
    assert all(topic.queries and topic.title_words for topic in topics)
    assert topic_by_id("industry:bakery").title_words == catalog_industry("10.71").title_words


@pytest.mark.parametrize(
    ("title", "about"),
    [
        ("ЦБ сохранил ключевую ставку 14%", True),
        ("Банк России оставил ставку без изменений", True),
        ("Ozon запустил доставку за час", False),  # «ставк» внутри «доставку» не считается
        ("Губернатор поздравил пищевиков", False),
    ],
)
def test_title_is_about_a_topic_only_if_a_topic_word_starts_one_of_its_words(title, about):
    assert MACRO_TOPICS["macro:key_rate"].covers(title) is about


def test_topic_without_title_words_takes_everything_the_source_found():
    assert keyword_topic("экспорт сахара").covers("Любой заголовок") is True


@pytest.mark.parametrize(
    ("topic", "title", "about"),
    [
        (trade_topic("КИТАЙ"), "Китайские производители снизили цены", True),
        (trade_topic("ЛИТВА"), "Литовские порты потеряли транзит", True),
        (trade_topic("ЛИТВА"), "В Молдавии фермеры потребовали ограничить импорт зерна", False),
        (trade_topic("ТУРЦИЯ"), "Турецкий экспорт вырос на 5%", True),
        (trade_topic("АВСТРИЯ"), "Австралия подняла пошлины", False),
        (region_topic("Новосибирская область"), "В Новосибирске открылся завод", True),
        (region_topic("Омская область"), "Омский НПЗ нарастил переработку", True),
        (region_topic("Ивановская область"), "Иванов назначен министром", False),
        (region_topic("Коми (Республика)"), "Комитет Госдумы одобрил закон", False),
    ],
)
def test_country_and_region_are_recognised_in_titles(topic, title, about):
    assert topic.covers(title) is about


def test_saved_country_and_region_topics_are_restored_from_their_titles():
    china = trade_topic("КИТАЙ")
    moscow = region_topic("Москва")

    assert known_topic(china.id, "trade", china.title) == china
    assert known_topic(moscow.id, "region", moscow.title) == moscow
    assert known_topic("query:сахар-1", "query", "сахар") is None

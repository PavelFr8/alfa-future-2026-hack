"""Каталог тем и правила, по которым темы подбираются для конкретной компании."""

import hashlib
import re

from apps.companies.domain import CompanyProfile

from .industries import INDUSTRIES, Industry
from .places import country_words, region_words
from .topics import TopicKind, TopicMatch, TopicSpec

MAX_TRADE_COUNTRIES = 3
MAX_COUNTERPARTY_INDUSTRIES = 2
ALL_COMPANIES = "все компании"
# Причина темы из аудированного среза: «наблюдаемый out поток: ОКВЭД 41, доля 0.1234 …».
PAYMENT_FLOW = re.compile(r"наблюдаемый (in|out) поток: ОКВЭД \S+, доля ([0-9.]+)")


def _macro(slug: str, title: str, queries: tuple[str, ...], words: tuple[str, ...]) -> TopicSpec:
    return TopicSpec(f"macro:{slug}", TopicKind.MACRO, title, queries, words)


# Начала слов — как в словаре отраслей (industries.py): без них в заголовке заметка не про тему.
# Без этой проверки решение ЦБ попадало и в «Рынок труда», а в «Санкции» — вся геополитика.
MACRO_TOPICS = {
    topic.id: topic
    for topic in (
        _macro(
            "key_rate",
            "Ключевая ставка ЦБ",
            ("ключевая ставка ЦБ",),
            ("ставк", "цб", "центробанк", "банк росси", "набиуллин", "регулятор", "денежно-кредит"),
        ),
        _macro(
            "inflation",
            "Инфляция",
            ("инфляция в России",),
            (
                "инфляц",
                "цены",
                "цена",
                "ценам",
                "ценах",
                "подорож",
                "дорожа",
                "дешеве",
                "потребительск",
                "дефляц",
            ),
        ),
        _macro(
            "fx_rub",
            "Курс рубля",
            ("курс рубля",),
            ("курс", "рубл", "доллар", "евро", "юан", "валют"),
        ),
        _macro(
            "credit",
            "Кредитование бизнеса",
            ("кредиты для бизнеса ставки",),
            ("кредит", "ставк", "заем", "займ", "банк", "ипотек", "лизинг", "заемщик"),
        ),
        _macro(
            "deposits",
            "Депозиты для бизнеса",
            ("ставки по депозитам",),
            ("депозит", "вклад", "ставк", "сбережен", "накоплен"),
        ),
        _macro(
            "labor",
            "Рынок труда",
            ("рынок труда зарплаты",),
            (
                "зарплат",
                "кадр",
                "работ",
                "труд",
                "персонал",
                "вакан",
                "безработ",
                "мрот",
                "найм",
                "сотрудник",
            ),
        ),
        _macro(
            "taxes",
            "Налоги для бизнеса",
            ("налоги для бизнеса",),
            ("налог", "ндс", "ндфл", "фнс", "пошлин", "сбор", "бюджет", "усн"),
        ),
        _macro(
            "sanctions",
            "Санкции и внешняя торговля",
            ("санкции внешняя торговля",),
            (
                "санкц",
                "экспорт",
                "импорт",
                "внешнеторг",
                "внешн",
                "торгов",
                "пошлин",
                "ограничен",
                "параллельн",
                "товарооборот",
            ),
        ),
    )
}
_INDUSTRY_BY_SLUG = {industry.slug: industry for industry in INDUSTRIES.values()}

_TRANSLIT = str.maketrans(
    {
        "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ж": "zh", "з": "z",
        "и": "i", "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p",
        "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f", "х": "kh", "ц": "ts", "ч": "ch",
        "ш": "sh", "щ": "shch", "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
    }
)  # fmt: skip


def slugify(text: str) -> str:
    latin = text.lower().replace("ё", "е").translate(_TRANSLIT)
    return re.sub(r"[^a-z0-9]+", "-", latin).strip("-")


def catalog_industry(okved_code: str) -> TopicSpec | None:
    """Отрасль из словаря по подгруппе, группе или разделу ОКВЭД — по самому точному ключу;
    None, если в словаре её нет."""
    for key in (okved_code[:5], okved_code[:4], okved_code[:2]):
        if key in INDUSTRIES:
            return _industry_spec(INDUSTRIES[key])
    return None


def _industry_spec(industry: Industry) -> TopicSpec:
    return TopicSpec(
        f"industry:{industry.slug}",
        TopicKind.INDUSTRY,
        industry.title,
        industry.queries,
        industry.words,
    )


def industry_topic(okved_code: str, okved_name: str) -> TopicSpec:
    known = catalog_industry(okved_code)
    if known is not None:
        return known
    # Раздела нет в словаре — ищем по самому названию вида деятельности. Id берём по полному
    # коду: у разных кодов одного раздела разные названия, и тема не должна их перетирать.
    words = [word for word in okved_name.lower().split() if len(word) > 2]
    query = " ".join(words[:4]) or okved_code
    topic_id = f"industry:okved-{okved_code.replace('.', '-')}"
    return TopicSpec(topic_id, TopicKind.INDUSTRY, okved_name, (query,))


def trade_topic(country: str) -> TopicSpec:
    title = country_title(country)
    # Без слова «Россия»: оно есть почти в каждой новости и только добавляет шума.
    return TopicSpec(
        f"trade:{slugify(title)}",
        TopicKind.TRADE,
        title,
        (f"{title} импорт экспорт",),
        country_words(title),
    )


def region_topic(region: str) -> TopicSpec:
    return TopicSpec(
        f"region:{slugify(region)}",
        TopicKind.REGION,
        region,
        (f"{region} экономика бизнес",),
        region_words(region),
    )


def keyword_topic(keywords: str) -> TopicSpec:
    query = " ".join(keywords.lower().split())
    # Хэш нужен, чтобы длинные запросы с одинаковым началом не попали в одну тему.
    digest = hashlib.sha256(query.encode()).hexdigest()[:8]
    return TopicSpec(f"query:{slugify(query)[:60]}-{digest}", TopicKind.QUERY, query, (query,))


def known_topic(topic_id: str, kind: str, title: str) -> TopicSpec | None:
    """Тема каталога по той, что сохранена в базе: страны и регионы восстанавливаются по
    названию, остальные — по id. None — темы нет в каталоге (например, запрос по словам)."""
    if kind == TopicKind.TRADE:
        return trade_topic(title)
    if kind == TopicKind.REGION:
        return region_topic(title)
    return topic_by_id(topic_id)


def topic_by_id(topic_id: str) -> TopicSpec | None:
    if topic_id in MACRO_TOPICS:
        return MACRO_TOPICS[topic_id]
    kind, _, slug = topic_id.partition(":")
    if kind == TopicKind.INDUSTRY and slug in _INDUSTRY_BY_SLUG:
        return _industry_spec(_INDUSTRY_BY_SLUG[slug])
    return None


def country_title(name: str) -> str:
    """«ЮЖНАЯ КОРЕЯ» → «Южная Корея»; короткие аббревиатуры вроде «ОАЭ» не трогаем."""
    words = []
    for word in name.split():
        if word.lower() == "и":
            words.append("и")
        elif len(word) <= 3:
            words.append(word)
        else:
            words.append("-".join(part.capitalize() for part in word.split("-")))
    return " ".join(words)


FLAG_REASONS = {
    "CL_PRODUCT_LOA_MARK=1": "Есть кредит",
    "CL_PRODUCT_LEA_MARK=1": "Есть лизинг",
    "FACTORING_MARK=1": "Пользуется факторингом",
    "CL_PRODUCT_DEP_MARK=1": "Есть депозит",
    "CL_PRODUCT_ZPP_MARK=1": "Зарплатный проект",
    "FTS_FLAG=1": "Ведёт внешнюю торговлю",
    ALL_COMPANIES: "Важно для любого бизнеса",
}


def describe_reason(reason: str) -> str:
    """Признак из matched_by словами для клиента: «CL_PRODUCT_LOA_MARK=1» → «Есть кредит»."""
    if reason in FLAG_REASONS:
        return FLAG_REASONS[reason]
    name, _, value = reason.partition("=")
    if name == "MAINOKVED_CODE":
        return f"Основной вид деятельности, ОКВЭД {value}"
    if name == "FTS_COUNTRY_NAME":
        return f"Внешняя торговля: {country_title(value)}"
    if name == "AMOUNT_WORKERS_FNS_GRADATION":
        return f"Численность персонала: {value.lower().replace('-', '–')}"
    if name == "REGION":
        return f"Регион работы: {value}"
    if name == "keywords":
        return f"Запрос: {value}"
    # Платёж показывает только, куда идут деньги, а не кто кому поставщик или покупатель.
    if reason.startswith("контрагент"):
        partner = "плательщика" if "(payer)" in reason else "получателя платежей"
        return f"Отрасль крупного {partner}"
    flow = PAYMENT_FLOW.match(reason)
    if flow:
        direction, share = flow.groups()
        percent = round(float(share) * 100)
        amount = f"{percent}%" if percent else "меньше 1%"
        if direction == "in":
            return f"Отрасль плательщиков: {amount} входящих платежей"
        return f"Отрасль получателей платежей: {amount} исходящих платежей"
    return reason


def derive_topics(profile: CompanyProfile) -> list[TopicMatch]:
    """Темы, новости по которым важны компании, от самых важных к фоновым.

    Веса подобраны вручную: 1.0 — своя отрасль, 0.7–0.9 — темы, завязанные на
    продукты и внешнюю торговлю компании, 0.4–0.6 — общий фон.
    """
    own_industry = industry_topic(profile.okved_code, profile.okved_name)
    matches = [TopicMatch(own_industry, 1.0, (f"MAINOKVED_CODE={profile.okved_code}",))]
    matches += _macro_topics(profile)
    matches += _trade_topics(profile)
    if profile.region:
        matches.append(TopicMatch(region_topic(profile.region), 0.4, (f"REGION={profile.region}",)))
    matches += _counterparty_topics(profile, skip={own_industry.id})

    strongest: dict[str, TopicMatch] = {}
    for match in matches:
        current = strongest.get(match.spec.id)
        if current is None or match.weight > current.weight:
            strongest[match.spec.id] = match
    return sorted(strongest.values(), key=lambda match: (-match.weight, match.spec.id))


def _macro_topics(profile: CompanyProfile) -> list[TopicMatch]:
    def macro(slug: str, weight: float, *matched_by: str) -> TopicMatch:
        return TopicMatch(MACRO_TOPICS[f"macro:{slug}"], weight, matched_by)

    borrowing = [
        reason
        for reason, applies in (
            ("CL_PRODUCT_LOA_MARK=1", profile.has_credit),
            ("CL_PRODUCT_LEA_MARK=1", profile.has_leasing),
            ("FACTORING_MARK=1", profile.has_factoring),
        )
        if applies
    ]
    staff = [
        reason
        for reason, applies in (
            ("CL_PRODUCT_ZPP_MARK=1", profile.has_salary_project),
            (f"AMOUNT_WORKERS_FNS_GRADATION={profile.workers}", profile.has_large_workforce),
        )
        if applies
    ]

    topics = [macro("inflation", 0.5, ALL_COMPANIES), macro("taxes", 0.4, ALL_COMPANIES)]
    if borrowing:
        topics += [macro("key_rate", 0.9, *borrowing), macro("credit", 0.8, *borrowing)]
    else:
        topics.append(macro("key_rate", 0.5, ALL_COMPANIES))
    if profile.has_foreign_trade:
        topics += [macro("fx_rub", 0.8, "FTS_FLAG=1"), macro("sanctions", 0.7, "FTS_FLAG=1")]
    else:
        topics.append(macro("fx_rub", 0.5, ALL_COMPANIES))
    if profile.has_deposit:
        topics.append(macro("deposits", 0.6, "CL_PRODUCT_DEP_MARK=1"))
    if staff:
        topics.append(macro("labor", 0.6, *staff))
    return topics


def _trade_topics(profile: CompanyProfile) -> list[TopicMatch]:
    return [
        TopicMatch(trade_topic(country), 0.8, (f"FTS_COUNTRY_NAME={country}",))
        for country in profile.trade_countries[:MAX_TRADE_COUNTRIES]
    ]


def _counterparty_topics(profile: CompanyProfile, skip: set[str]) -> list[TopicMatch]:
    """Отрасли наблюдаемых платёжных связей; экономическая роль неизвестна."""
    if profile.snapshot_id:
        by_topic = {}
        for exposure in profile.sector_exposure:
            if exposure["okved2"] == "__UNPROFILED__":
                continue
            spec = _counterparty_industry(exposure["okved2"])
            if spec is None or spec.id in skip:
                continue
            share = float(exposure["share"])
            reason = (
                f"наблюдаемый {exposure['direction']} поток: ОКВЭД {exposure['okved2']}, "
                f"доля {share:.4f} от всего потока без самопереводов"
            )
            current = by_topic.get(spec.id)
            weight = min(0.8, 0.2 + 0.6 * share)
            by_topic[spec.id] = TopicMatch(
                spec,
                max(weight, current.weight if current else 0),
                (*(current.matched_by if current else ()), reason),
            )
        return sorted(by_topic.values(), key=lambda item: (-item.weight, item.spec.id))[
            :MAX_COUNTERPARTY_INDUSTRIES
        ]
    topics = []
    seen = set(skip)
    for link in sorted(profile.counterparties, key=lambda link: link.amount, reverse=True):
        if not link.okved_code:
            continue
        spec = _counterparty_industry(link.okved_code, link.okved_name)
        if spec is None or spec.id in seen:
            continue
        seen.add(spec.id)
        reason = f"контрагент {link.company_id} ({link.role}), ОКВЭД {link.okved_code}"
        topics.append(TopicMatch(spec, 0.6, (reason,)))
        if len(topics) == MAX_COUNTERPARTY_INDUSTRIES:
            break
    return topics


def _counterparty_industry(okved_code: str, okved_name: str = "") -> TopicSpec | None:
    """Отрасль контрагента. Если её нет в словаре и нет названия, искать нечем: по голому
    коду ОКВЭД («09») Яндекс находит что угодно."""
    known = catalog_industry(okved_code)
    if known is None and okved_name:
        return industry_topic(okved_code, okved_name)
    return known

"""Каталог тем и правила, по которым темы подбираются для конкретной компании."""

import hashlib
import re

from apps.companies.domain import CompanyProfile

from .topics import TopicKind, TopicMatch, TopicSpec

MAX_TRADE_COUNTRIES = 3
MAX_COUNTERPARTY_INDUSTRIES = 2
ALL_COMPANIES = "все компании"
# Причина темы из аудированного среза: «наблюдаемый out поток: ОКВЭД 41, доля 0.1234 …».
PAYMENT_FLOW = re.compile(r"наблюдаемый (in|out) поток: ОКВЭД \S+, доля ([0-9.]+)")


def _macro(slug: str, title: str, query: str) -> TopicSpec:
    return TopicSpec(f"macro:{slug}", TopicKind.MACRO, title, (query,))


MACRO_TOPICS = {
    topic.id: topic
    for topic in (
        _macro("key_rate", "Ключевая ставка ЦБ", "ключевая ставка ЦБ"),
        _macro("inflation", "Инфляция", "инфляция в России"),
        _macro("fx_rub", "Курс рубля", "курс рубля"),
        _macro("credit", "Кредитование бизнеса", "кредиты для бизнеса ставки"),
        _macro("deposits", "Депозиты для бизнеса", "ставки по депозитам"),
        _macro("labor", "Рынок труда", "рынок труда зарплаты"),
        _macro("taxes", "Налоги для бизнеса", "налоги для бизнеса"),
        _macro("sanctions", "Санкции и внешняя торговля", "санкции внешняя торговля"),
    )
}

# Ключ — группа ОКВЭД («46.3») или раздел («46»). Сначала ищем группу, затем раздел.
INDUSTRIES: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "01": (
        "agriculture",
        "Сельское хозяйство",
        ("сельское хозяйство", "агропромышленный комплекс"),
    ),
    "02": ("forestry", "Лесное хозяйство", ("лесозаготовки",)),
    "03": ("fishing", "Рыболовство", ("рыбная отрасль",)),
    "05": ("coal", "Добыча угля", ("угольная отрасль",)),
    "06": ("oil_gas", "Нефть и газ", ("нефтегазовая отрасль", "цены на нефть")),
    "07": ("metal_ores", "Добыча металлических руд", ("добыча руды",)),
    "08": ("mining", "Добыча полезных ископаемых", ("добыча полезных ископаемых",)),
    "10": ("food", "Пищевая промышленность", ("пищевая промышленность",)),
    "11": ("beverages", "Производство напитков", ("рынок напитков",)),
    "13": ("textile", "Текстильное производство", ("текстильная промышленность",)),
    "14": ("apparel", "Производство одежды", ("рынок одежды",)),
    "16": ("wood", "Деревообработка", ("лесопромышленный комплекс",)),
    "17": ("paper", "Целлюлозно-бумажная промышленность", ("целлюлозно-бумажная промышленность",)),
    "18": ("printing", "Полиграфия", ("полиграфия",)),
    "19": ("oil_refining", "Нефтепереработка", ("нефтепереработка топливо",)),
    "20": ("chemicals", "Химическая промышленность", ("химическая промышленность",)),
    "21": ("pharma", "Фармацевтика", ("фармацевтический рынок",)),
    "22": ("plastics", "Резина и пластмассы", ("производство пластмасс",)),
    "23": ("building_materials", "Стройматериалы", ("производство стройматериалов",)),
    "24": ("metallurgy", "Металлургия", ("металлургия цены на сталь",)),
    "25": ("metal_products", "Металлоизделия", ("металлообработка",)),
    "26": ("electronics", "Электроника", ("производство электроники",)),
    "27": ("electrical_equipment", "Электрооборудование", ("производство электрооборудования",)),
    "28": ("machinery", "Машиностроение", ("машиностроение",)),
    "29": ("automotive", "Автопром", ("производство автомобилей",)),
    "30": ("transport_equipment", "Транспортное машиностроение", ("транспортное машиностроение",)),
    "31": ("furniture", "Мебельная промышленность", ("мебельная промышленность",)),
    "33": (
        "equipment_repair",
        "Ремонт и монтаж оборудования",
        ("ремонт промышленного оборудования",),
    ),
    "35": ("energy", "Электроэнергетика", ("электроэнергетика тарифы",)),
    "38": ("waste", "Обращение с отходами", ("переработка отходов",)),
    "41": ("construction", "Строительство зданий", ("строительство жилья", "девелоперы")),
    "42": ("infrastructure", "Инфраструктурное строительство", ("строительство дорог",)),
    "43": ("construction_works", "Строительные работы", ("строительные подрядчики",)),
    "45": (
        "auto_trade",
        "Продажа и обслуживание автомобилей",
        ("продажи автомобилей", "автозапчасти"),
    ),
    "46": ("wholesale", "Оптовая торговля", ("оптовая торговля",)),
    "46.3": (
        "wholesale_food",
        "Оптовая торговля продуктами и напитками",
        ("оптовая торговля продуктами", "рынок напитков"),
    ),
    "46.4": (
        "wholesale_consumer",
        "Оптовая торговля товарами для дома",
        ("импорт потребительских товаров",),
    ),
    "46.5": (
        "wholesale_equipment",
        "Оптовая торговля техникой",
        ("рынок электроники и оборудования",),
    ),
    "46.7": (
        "wholesale_industrial",
        "Оптовая торговля сырьём и материалами",
        ("цены на металл и стройматериалы",),
    ),
    "47": ("retail", "Розничная торговля", ("розничная торговля", "потребительский спрос")),
    "49": ("land_transport", "Наземный транспорт", ("грузоперевозки",)),
    "49.4": ("trucking", "Автомобильные грузоперевозки", ("автомобильные грузоперевозки",)),
    "50": ("water_transport", "Водный транспорт", ("морские перевозки",)),
    "51": ("air_transport", "Авиаперевозки", ("авиаперевозки",)),
    "52": ("logistics", "Логистика и склады", ("складская логистика",)),
    "53": ("courier", "Курьерская доставка", ("курьерская доставка",)),
    "55": ("hotels", "Гостиничный бизнес", ("гостиничный бизнес",)),
    "56": ("food_service", "Общепит", ("ресторанный бизнес",)),
    "58": ("publishing", "Издательская деятельность", ("книжный рынок",)),
    "59": ("media_production", "Кино и видеопроизводство", ("кинопроизводство",)),
    "60": ("broadcasting", "Телевидение и радио", ("телевизионная реклама",)),
    "61": ("telecom", "Телекоммуникации", ("операторы связи",)),
    "62": ("it", "Разработка ПО", ("разработка ПО", "импортозамещение ПО")),
    "63": ("it_services", "IT-сервисы и данные", ("цифровые сервисы",)),
    "64": ("finance", "Финансовые услуги", ("финансовый рынок",)),
    "65": ("insurance", "Страхование", ("страховой рынок",)),
    "66": ("financial_services", "Фондовый рынок", ("фондовый рынок",)),
    "68": ("real_estate", "Недвижимость", ("рынок недвижимости",)),
    "68.2": ("rental_real_estate", "Аренда недвижимости", ("аренда коммерческой недвижимости",)),
    "68.3": ("property_management", "Управление недвижимостью", ("управляющие компании ЖКХ",)),
    "69": ("legal_accounting", "Право и бухгалтерия", ("изменения законодательства для бизнеса",)),
    "70": ("consulting", "Управленческий консалтинг", ("консалтинговый рынок",)),
    "71": ("engineering", "Инжиниринг и проектирование", ("инжиниринг проектирование",)),
    "72": ("rnd", "Научные исследования", ("финансирование научных исследований",)),
    "73": ("advertising", "Реклама и маркетинг", ("рекламный рынок",)),
    "77": ("rental_leasing", "Аренда и лизинг", ("рынок лизинга",)),
    "78": ("staffing", "Подбор персонала", ("подбор персонала",)),
    "79": ("travel", "Туризм", ("туристический рынок",)),
    "80": ("security", "Охранные услуги", ("охранный бизнес",)),
    "81": ("facility_management", "Обслуживание зданий", ("обслуживание зданий",)),
    "82": ("business_support", "Административные услуги", ("аутсорсинг бизнес-процессов",)),
    "85": ("education", "Образование", ("рынок образования",)),
    "86": ("healthcare", "Здравоохранение", ("частная медицина",)),
    "93": ("sport_leisure", "Спорт и развлечения", ("фитнес-индустрия",)),
    "96": ("personal_services", "Бытовые услуги", ("сфера услуг",)),
}
_INDUSTRY_BY_SLUG = {slug: (title, queries) for slug, title, queries in INDUSTRIES.values()}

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
    """Отрасль из словаря по группе или разделу ОКВЭД; None, если в словаре её нет."""
    for key in (okved_code[:4], okved_code[:2]):
        if key in INDUSTRIES:
            slug, title, queries = INDUSTRIES[key]
            return TopicSpec(f"industry:{slug}", TopicKind.INDUSTRY, title, queries)
    return None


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
        f"trade:{slugify(title)}", TopicKind.TRADE, title, (f"{title} импорт экспорт",)
    )


def region_topic(region: str) -> TopicSpec:
    return TopicSpec(
        f"region:{slugify(region)}", TopicKind.REGION, region, (f"{region} экономика бизнес",)
    )


def keyword_topic(keywords: str) -> TopicSpec:
    query = " ".join(keywords.lower().split())
    # Хэш нужен, чтобы длинные запросы с одинаковым началом не попали в одну тему.
    digest = hashlib.sha256(query.encode()).hexdigest()[:8]
    return TopicSpec(f"query:{slugify(query)[:60]}-{digest}", TopicKind.QUERY, query, (query,))


def topic_by_id(topic_id: str) -> TopicSpec | None:
    if topic_id in MACRO_TOPICS:
        return MACRO_TOPICS[topic_id]
    kind, _, slug = topic_id.partition(":")
    if kind == TopicKind.INDUSTRY and slug in _INDUSTRY_BY_SLUG:
        title, queries = _INDUSTRY_BY_SLUG[slug]
        return TopicSpec(topic_id, TopicKind.INDUSTRY, title, queries)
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

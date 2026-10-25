"""Нативная реклама: продукт банка рядом с выводом, к которому он подходит.

Модель продукты не предлагает: это запрещает промпт агента, а ревьюер такие выводы
отклоняет. Блоки добавляет код по каталогу, уже после проверки выводов, и подписывает их
как рекламу. Ставок и условий в тексте нет — их называет менеджер.
"""

from dataclasses import dataclass

MAX_OFFERS = 2


@dataclass(frozen=True)
class Product:
    id: str
    title: str
    text: str
    # Почему продукт показан именно этой компании — клиент видит это под блоком.
    reason: str
    url: str
    # Темы новостей, к выводам по которым продукт подходит; «trade:» — любая страна.
    topics: tuple[str, ...]
    kinds: tuple[str, ...]
    # Признак профиля, без которого продукт не нужен, и признак, что он у компании уже есть.
    requires: str = ""
    owned: str = ""

    def fits(self, kind: str, topic_ids: set[str], company: dict) -> bool:
        if kind not in self.kinds:
            return False
        if self.requires and not company.get(self.requires):
            return False
        if self.owned and company.get(self.owned):
            return False
        return any(
            topic_id == topic or (topic.endswith(":") and topic_id.startswith(topic))
            for topic in self.topics
            for topic_id in topic_ids
        )


PRODUCTS = (
    Product(
        id="ved",
        title="Валютный контроль и ВЭД",
        text=(
            "Персональный валютный контролёр, досье по контрактам и календарь сроков ВЭД, "
            "а для расчётов — сделки, которые фиксируют курс заранее."
        ),
        reason="Вывод касается курса или внешней торговли, а у компании есть ВЭД.",
        url="https://alfabank.ru/corporate/ved/currency_control/",
        topics=("macro:fx_rub", "macro:sanctions", "trade:"),
        kinds=("risk", "opportunity", "neutral"),
        requires="has_foreign_trade",
    ),
    Product(
        id="factoring",
        title="Факторинг",
        text=(
            "Деньги за отгрузку сразу, а не после отсрочки покупателю: оборотный капитал "
            "без нового кредита."
        ),
        reason="Вывод о дорогих деньгах, а факторинга в Альфа-Банке у компании нет.",
        url="",
        topics=("macro:key_rate", "macro:credit"),
        kinds=("risk",),
        owned="has_factoring",
    ),
    Product(
        id="deposits",
        title="Депозиты для бизнеса",
        text=(
            "Свободные деньги приносят доход, пока ставки высокие: депозит на нужный срок "
            "или процент на остаток по счёту."
        ),
        reason="Вывод о ставках, а депозита в Альфа-Банке у компании нет.",
        url="https://alfabank.ru/sme/deposits/",
        topics=("macro:key_rate", "macro:deposits", "macro:inflation"),
        kinds=("opportunity", "neutral"),
        owned="has_deposit",
    ),
    Product(
        id="leasing",
        title="Лизинг оборудования и транспорта",
        text="Техника и оборудование без единовременной оплаты: платежи растянуты на срок работы.",
        reason="Вывод о стоимости финансирования, а лизинга в Альфа-Банке у компании нет.",
        url="",
        topics=("macro:credit",),
        kinds=("opportunity",),
        owned="has_leasing",
    ),
    Product(
        id="salary",
        title="Зарплатный проект",
        text="Реестры на зарплату прямо из 1С и карты для сотрудников с доставкой в офис.",
        reason="Вывод о рынке труда, а зарплатного проекта в Альфа-Банке у компании нет.",
        url="https://alfabank.ru/sme/salaryproject/",
        topics=("macro:labor",),
        kinds=("risk", "opportunity", "neutral"),
        owned="has_salary_project",
    ),
)


def pick_offers(report: dict) -> list[dict]:
    """Продукты к проверенным выводам: сначала к стратегическим, каждый продукт один раз."""
    company = report.get("company", {})
    # В сводках matched_by источника — темы его события (BriefTools.collect), а не причины
    # выбора темы, как в отчёте из командной строки.
    topics_of_source = {
        source["source_id"]: source.get("matched_by", []) for source in report.get("sources", [])
    }
    sources_of_fact = {
        fact["id"]: [evidence["source_id"] for evidence in fact.get("evidence", [])]
        for fact in report.get("facts", [])
    }
    offers, shown = [], set()
    for card in report.get("strategy_cards", []) + report.get("expert_cards", []):
        topic_ids = {
            topic_id
            for fact_id in card.get("fact_ids", [])
            for source_id in sources_of_fact.get(fact_id, [])
            for topic_id in topics_of_source.get(source_id, [])
        }
        product = next(
            (
                product
                for product in PRODUCTS
                if product.id not in shown and product.fits(card["kind"], topic_ids, company)
            ),
            None,
        )
        if product is None:
            continue
        shown.add(product.id)
        offers.append(
            {
                "card_id": card["id"],
                "product_id": product.id,
                "title": product.title,
                "text": product.text,
                "reason": product.reason,
                "url": product.url,
            }
        )
        if len(offers) == MAX_OFFERS:
            break
    return offers

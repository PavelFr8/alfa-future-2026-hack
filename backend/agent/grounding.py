"""
Bind each displayed quantity to a backend-owned metric, label and provenance.

The model selects observations and writes qualitative interpretations. It cannot
rename a metric, provide its value, or insert a different number in its prose.
Heuristic scope checks supplement (and do not replace) reasoned model review.
"""

import re
from datetime import date
from decimal import Decimal, InvalidOperation

from agent.metrics import payment_diagnostics

PROSE_FIELDS = ("inference", "alternative", "decision", "verification", "client_takeaway")
CHECK_DIMENSIONS = ("evidence", "inference", "decision", "scope", "distinct")

PAYMENT_LABELS = {
    "total": "Объём {flow} платежей выборки",
    "payment_count": "Число {flow} платежей выборки",
    "counterparties": "Число {parties} выборки",
    "top1_share": "Доля крупнейшего {party} в объёме {flow} платежей",
    "top3_share": "Доля трёх крупнейших {parties} в объёме {flow} платежей",
    "profile_coverage": "Покрытие профилями объёма {flow} платежей",
    "hhi": "Индекс концентрации {flow} платежей по идентификаторам",
    "intragroup_amount": "Объём {flow} переводов внутри известной группы",
    "between_known_groups_amount": "Объём {flow} переводов между разными известными группами",
    "unclassified_group_amount": "Объём {flow} переводов с неизвестной группой контрагента",
    "mean_payment": "Средний размер {single} платежа выборки",
    "largest_counterparty_amount": "Расчётный объём крупнейшего {party}",
    "top1_exceeds_profiled_share": "Превышение доли крупнейшего {party} над покрытием профилями",
    "top1_profiled": "Наличие профиля крупнейшего {party} доказано объёмными ограничениями",
    "top1_known_intragroup": "Принадлежность крупнейшего {party} известной группе доказана",
    "top3_unprofiled_amount_lower_bound": (
        "Нижняя граница объёма без профилей среди трёх крупнейших {parties}"
    ),
    "outside_known_group_amount": (
        "Объём {flow} переводов вне известной группы, включая неизвестные группы"
    ),
    "intragroup_share": "Доля {flow} переводов внутри известной группы",
    "unprofiled_amount": "Расчётный объём {flow} платежей без профилей контрагентов",
}
OTHER_LABELS = {
    "has_credit": "Наличие кредита по отметке источника",
    "has_leasing": "Наличие лизинга по отметке источника",
    "has_deposit": "Наличие депозита по отметке источника",
    "has_foreign_trade": "Внешнеэкономическая деятельность по отметке источника",
    "okved_name": "Основная деятельность по профилю",
    "region": "Регион регистрации по профилю",
    "revenue": "Выручка компании за год, указанный в источнике",
    "payment_stats.observed_net_flow": "Разность наблюдаемых входящих и исходящих потоков",
    "net_flow": "Разность наблюдаемых входящих и исходящих потоков",
    "out_to_in": "Отношение исходящего объёма к входящему",
    "revenue_share_of_known_group": "Доля выручки компании в сумме известной выручки группы",
    "group_stats.member_count_observed": "Число наблюдаемых участников группы",
    "group_stats.member_revenue_sum_known_2025": (
        "Сумма известной выручки участников группы за 2025 год"
    ),
    "group_stats.revenue_known_members": "Число участников группы с известной выручкой",
    "group_stats.revenue_missing_members": "Число участников группы без известной выручки",
}


def metric_label(key):
    if key in OTHER_LABELS:
        return OTHER_LABELS[key]
    short = key.removeprefix("payment_stats.")
    side, _, name = short.partition("_")
    if side not in {"in", "out"} or name not in PAYMENT_LABELS:
        return None
    return PAYMENT_LABELS[name].format(
        flow="входящих" if side == "in" else "исходящих",
        party="плательщика" if side == "in" else "получателя",
        parties="плательщиков" if side == "in" else "получателей",
        single="входящего" if side == "in" else "исходящего",
    )


def display_value(value, unit):
    if unit == "text":
        return str(value)
    if unit == "boolean":
        return "да" if value == "1" or value is True else "нет"
    number = Decimal(str(value))
    if unit == "currency":
        for scale, suffix in ((10**9, "млрд руб."), (10**6, "млн руб."), (1000, "тыс. руб.")):
            if abs(number) >= scale:
                return f"{number / scale:.2f}".replace(".", ",") + " " + suffix
        return f"{number:.2f}".replace(".", ",") + " руб."
    if unit == "share":
        return f"{number * 100:.2f}".replace(".", ",") + "%"
    if unit == "share_gap":
        return f"{number * 100:.2f}".replace(".", ",") + " п. п."
    if unit == "ratio":
        return f"{number:.4f}".replace(".", ",")
    return format(number, "f")


def observation_catalog(company):
    """A bounded, semantic whitelist: IDs and arbitrary numeric metadata are excluded."""
    catalog = {}
    evidence = company.get("company_evidence", {})
    for key, item in evidence.items():
        label = metric_label(key)
        if not label or item.get("value") is None:
            continue
        if type(item["value"]) is bool or key in {"okved_name", "region"}:
            unit = "boolean" if type(item["value"]) is bool else "text"
            if unit == "text" and not item["value"]:
                continue
            catalog["C:" + key] = {
                "label": label,
                "value": item["value"],
                "unit": unit,
                "company_fields": [key],
                "scope": "Отметка источника, не полный периметр бизнеса.",
            }
            continue
        try:
            value = Decimal(str(item.get("value")))
            if not value.is_finite():
                continue
        except (InvalidOperation, ValueError):
            continue
        if key.endswith(("top1_share", "top3_share", "hhi")):
            side = key.split(".")[-1].split("_")[0]
            if (
                evidence.get(f"payment_stats.{side}_concentration_usable", {}).get("value")
                is not True
            ):
                continue
        unit = (
            "currency"
            if (
                item.get("unit") == "RUB"
                or key == "revenue"
                or key.endswith(
                    ("_total", "_amount", "observed_net_flow", "member_revenue_sum_known_2025")
                )
            )
            else "share"
            if key.endswith(("_share", "_coverage"))
            else "ratio"
            if key.endswith("_hhi")
            else "count"
        )
        if unit == "share" and not 0 <= value <= 1:
            continue
        catalog["C:" + key] = {
            "label": label,
            "value": str(value),
            "unit": unit,
            "company_fields": [key],
            "period": item.get("period", company.get("period")),
            "scope": item.get("limitation", "Только предоставленный срез."),
        }
    for item in payment_diagnostics(company):
        label = metric_label(item["metric"])
        if not label:
            continue
        unit = item["unit"]
        if unit == "ratio" and item["metric"] != "out_to_in":
            unit = "share"
        catalog["M:" + item["metric"]] = {**item, "label": label, "unit": unit}
    for item in catalog.values():
        item["text"] = item["label"] + ": " + display_value(item["value"], item["unit"]) + "."
    return catalog


def inference_issues(finding):
    """Conservative checks for observed failure patterns; the reviewer checks all claims."""
    issues = []
    patterns = (
        r"достаточно[^.!?]{0,100}(?:одн|крупнейш|тр[её]х)",
        r"(?:вс[яюе]|основн\w*)\s+неопредел[её]нност[^.!?]{0,100}(?:тр[её]х|крупнейш|топ)",
        r"(?:наибольш\w*|максимальн\w*)[^.!?]{0,60}(?:неопредел[её]нност|пробел)",
        r"крупнейш\w*\s+(?:измеренн\w*\s+)?участник[^.!?]{0,70}групп",
    )
    for field in PROSE_FIELDS:
        text = finding.get(field, "")
        if re.search(
            r"\b(?:workers|fact_ids|company_evidence|payment_stats|has_foreign_trade|expert_ids)\b",
            text,
            re.I,
        ):
            issues.append(f"{field}: служебные поля разрешены только в ссылках, не в тексте")
        payer_claim = re.search(
            r"плательщик[^.!?]{0,100}(?P<verb>указывает|подтверждает|доказывает|означает)"
            r"[^.!?]{0,100}(?:клиент|заказчик)",
            text,
            re.I,
        )
        if payer_claim and not re.search(
            r"\bне(?:\s+\w+){0,2}\s+$",
            text[payer_claim.start() : payer_claim.start("verb")],
            re.I,
        ):
            issues.append(
                f"{field}: число плательщиков не доказывает число клиентов "
                "или опыт работы с заказчиками"
            )
        commercial_claim = re.search(
            r"компани[яи][^.!?]{0,40}(?:уже\s+)?"
            r"(?:работает|собирает\s+выручку|обслуживает)[^.!?]{0,100}"
            r"(?:заказчик|клиент)",
            text,
            re.I,
        )
        if commercial_claim:
            sentence = re.split(r"[.!?]", text[: commercial_claim.end()])[-1]
            if not re.search(
                r"если|при условии|гипотез|не доказыва|не означает|не подтвержд", sentence, re.I
            ):
                issues.append(
                    f"{field}: платёжный профиль не подтверждает сегменты клиентов "
                    "и опыт оказания им услуг; сформулируй проверяемую гипотезу"
                )
        numeric_text = re.sub(r"\b(?:3PL|B2B|B2C)\b|\bтоп[- ]?[13]\b", "", text, flags=re.I)
        if re.search(r"\d|[%₽]", numeric_text):
            issues.append(f"{field}: числа разрешены только в observations; выбери ID показателя")
        for pattern in patterns:
            for match in re.finditer(pattern, text, re.I):
                prefix = re.split(r"[.!?]", text[: match.start()])[-1]
                if not re.search(
                    r"не доказыва|не означает|нельзя|не следует|не утвержда", prefix, re.I
                ):
                    issues.append(
                        f"{field}: недоказанная полнота проверки или ранг: {match.group()}"
                    )
    return issues


def validate_grounded_finding(finding, company, catalog, facts=(), bank_sources=()):
    from agent.schemas.outputs import GroundedFinding

    form = GroundedFinding(data=finding)
    if not form.is_valid():
        return ["Контракт карточки нарушен: " + ", ".join(form.errors)]
    issues = inference_issues(finding)
    bank_by_id = {source["source_id"]: source for source in bank_sources}
    bank_refs = finding.get("bank_evidence", [])
    relation = finding.get("bank_relation", "unavailable")
    if relation == "unavailable" and finding.get("bank_view"):
        issues.append("bank_view: нельзя приписывать позицию банку при недоступных материалах")
    if relation == "not_applicable" and not bank_sources:
        issues.append("bank_relation: нельзя оценить применимость отсутствующих материалов")
    if relation in {"supported", "context"} and (not bank_refs or not finding.get("bank_view")):
        issues.append("bank_view: позиция банка требует цитаты и объяснения применимости")
    if bank_refs and relation not in {"supported", "context"}:
        issues.append("bank_evidence: не соответствует отмеченной связи с материалами банка")
    for evidence in bank_refs:
        source = bank_by_id.get(evidence["source_id"], {})
        quote = " ".join(evidence["quote"].split())
        if source.get("source_type") != "bank_analytics":
            issues.append("bank_evidence: источник не является аналитическим материалом банка")
        if not quote or quote not in " ".join(source.get("text", "").split()):
            issues.append("bank_evidence: цитата отсутствует в материале банка")
    cited_news = " ".join(
        fact.get("statement", "") for fact in facts if fact["id"] in finding["fact_ids"]
    )
    model_prose = " ".join(finding.get(field, "") for field in (*PROSE_FIELDS, "bank_view"))
    if re.search(r"заявлен\w*[^.]{0,120}банкрот|банкрот\w*[^.]{0,120}заявлен", cited_news, re.I):
        court_decision = any(
            not re.search(
                r"\bне(?:\s+\w+){0,3}\s+$",
                re.split(r"[.;!?]", cited_news[: match.start()])[-1],
                re.I,
            )
            for match in re.finditer(
                r"\b(?:суд\s+признал|признан[аоы]?)\s+[^.]{0,60}банкрот", cited_news, re.I
            )
        )
        if not court_decision and re.search(r"обанкротивш", model_prose, re.I):
            issues.append(
                "inference: подача заявления не означает признания банкротом; "
                "замени «обанкротившийся» во всех полях на точное описание стадии"
            )
    source_text = " ".join(
        [cited_news]
        + [
            evidence.get("quote", "")
            for fact in facts
            if fact["id"] in finding["fact_ids"]
            for evidence in fact.get("evidence", [])
        ]
        + [evidence["quote"] for evidence in bank_refs]
        + [
            item["value"]
            for item in company.get("company_evidence", {}).values()
            if isinstance(item.get("value"), str)
        ]
    )
    source_words = {word.casefold() for word in re.findall(r"[A-Za-zА-Яа-яЁё]+", source_text)}
    for field in PROSE_FIELDS:
        for word in re.findall(r"[A-Za-zА-Яа-яЁё]+", finding.get(field, "")):
            if (
                re.search(r"[A-Za-z]", word)
                and re.search(r"[А-Яа-яЁё]", word)
                and word.casefold() not in source_words
            ):
                issues.append(
                    f"{field}: смешение алфавитов в слове {word}; исправь только артефакт"
                )
    refs = finding["observations"]
    if not refs and not finding["company_fields"]:
        issues.append("Вывод требует конкретного основания из профиля компании")
    scope = finding.get("scope", "company")
    if scope == "event" and not finding["fact_ids"]:
        issues.append("event: требуется новостной факт")
    if scope == "synthesis" and len(set(finding["fact_ids"])) < 2:
        issues.append("synthesis: нужны разные новостные события")
    if scope == "synthesis":
        source_ids = {
            evidence["source_id"]
            for fact in facts
            if fact["id"] in finding["fact_ids"]
            for evidence in fact.get("evidence", [])
        }
        if len(source_ids) == 1:
            issues.append("synthesis: разные детали одной публикации не являются разными новостями")
    if len(refs) != len(set(refs)) or not set(refs) <= set(catalog):
        issues.append("observations: неизвестный или повторный ID показателя")
    if not set(finding["company_fields"]) <= set(company.get("company_evidence", {})):
        issues.append("company_fields: неизвестное поле профиля")
    if not set(finding["fact_ids"]) <= {fact["id"] for fact in facts}:
        issues.append("fact_ids: неизвестный новостной факт")
    return issues


def resolve_finding(draft, catalog):
    observations = [{"id": key, **catalog[key]} for key in draft["observations"]]
    fields = sorted(
        set(draft["company_fields"])
        | {key for observation in observations for key in observation["company_fields"]}
    )
    observation = " ".join(item["text"] for item in observations)
    text = (
        f"{observation} {draft['inference']} "
        f"Альтернативное объяснение: {draft['alternative']} "
        f"Для решения: {draft['decision']}"
    )
    return {
        "id": draft["id"],
        "kind": draft["kind"],
        "explanation": text,
        "company_fields": fields,
        "fact_ids": draft["fact_ids"],
        "grounding": {
            "draft": draft,
            "observations": observations,
            "policy": "backend_numbers_only",
        },
    }


def grounding_integrity(report):
    """Revalidate saved reports too, including their labels and final actions."""
    if report.get("pipeline") != "grounded":
        return []
    from agent.schemas.outputs import GroundedFinding, StrategicFinding

    company = report.get("company", {})
    catalog = observation_catalog(company)
    errors, by_id = [], {}
    for source in report.get("bank_sources", []):
        try:
            dates = [
                date.fromisoformat(source[key][:10])
                for key in ("published_at", "available_at")
                if source.get(key)
            ]
            if not dates:
                errors.append("bank_sources: invalid_publication_date")
            elif any(value > date.fromisoformat(report["as_of"][:10]) for value in dates):
                errors.append("bank_sources: future_material")
        except (KeyError, TypeError, ValueError):
            errors.append("bank_sources: invalid_publication_date")
    if report.get("analysis_mode") == "expert_cards":
        from agent.expert_workflow import card_hash

        experts = report.get("expert_cards", [])
        expert_ids = {item["id"] for item in experts}
        expected_hashes = {item["id"]: card_hash(item) for item in experts}
        if expected_hashes != report.get("expert_card_hashes", {}):
            errors.append("expert_cards: immutable_content_changed")
        if experts + report.get("strategy_cards", []) != report.get("findings", []):
            errors.append("expert_cards: publication_changed")
        parent_cards = {item["id"]: item for item in experts}
        if len(report.get("strategy_cards", [])) > 3:
            errors.append("strategy_cards: too_many_cards")
        for card in experts:
            draft = card.get("grounding", {}).get("draft", {})
            if draft.get("scope", "company") not in {"event", "company"} or draft.get("expert_ids"):
                errors.append("expert_cards: invalid_card_role")
        for card in report.get("strategy_cards", []):
            draft = card.get("grounding", {}).get("draft", {})
            if not StrategicFinding(data=draft).is_valid():
                errors.append("strategy_cards: invalid_card_contract")
            if card.get("id") not in {"I101", "I102", "I103"}:
                errors.append("strategy_cards: invalid_card_id")
            refs = card.get("grounding", {}).get("draft", {}).get("expert_ids", [])
            if not refs or not set(refs) <= expert_ids:
                errors.append("strategy_cards: invalid_expert_lineage")
            linked_facts = {
                fid for ref in refs if ref in parent_cards for fid in parent_cards[ref]["fact_ids"]
            }
            linked_fields = {
                key
                for ref in refs
                if ref in parent_cards
                for key in parent_cards[ref]["company_fields"]
            }
            if set(card.get("fact_ids", [])) != linked_facts or not linked_fields <= set(
                card.get("company_fields", [])
            ):
                errors.append("strategy_cards: inherited_evidence_changed")
    for finding in report.get("findings", []):
        draft = finding.get("grounding", {}).get("draft")
        form = GroundedFinding(data=draft)
        if not form.is_valid() or validate_grounded_finding(
            draft, company, catalog, report.get("facts", []), report.get("bank_sources", [])
        ):
            errors.append(f"{finding.get('id')}: invalid_grounding")
            continue
        expected = resolve_finding(draft, catalog)
        if any(finding.get(key) != value for key, value in expected.items()):
            errors.append(f"{finding.get('id')}: grounding_changed")
            continue
        by_id[finding["id"]] = draft
    for item in report.get("recommendations", []):
        refs = item.get("finding_ids", [])
        draft = by_id.get(refs[0]) if len(refs) == 1 else None
        if (
            not draft
            or item.get("action") != draft["verification"]
            or item.get("rationale") != draft["decision"]
        ):
            errors.append(f"{item.get('id')}: action_changed")
    return errors


def uncovered_news_facts(facts, findings, sources=()):
    """Coverage follows event packets, including separate publications of one event."""
    events = {s["source_id"]: s.get("cluster_id") or s["source_id"] for s in sources}
    cited = {fid for finding in findings for fid in finding["fact_ids"]}
    covered = {
        events.get(evidence["source_id"], evidence["source_id"])
        for fact in facts
        if fact["id"] in cited
        for evidence in fact.get("evidence", [])
    }
    return [
        fact["id"]
        for fact in facts
        if fact["id"] not in cited
        and not any(
            events.get(evidence["source_id"], evidence["source_id"]) in covered
            for evidence in fact.get("evidence", [])
        )
    ]

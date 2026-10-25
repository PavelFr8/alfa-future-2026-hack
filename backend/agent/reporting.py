"""Evidence-bound publication: one canonical document rendered to Markdown and HTML.

The writer and editorial reviewer may enrich the prose. All numeric tables,
source checks and missing-data actions are deterministic. Rejected prose falls
back section by section; a complete document remains available without an LLM.
Source support is never labelled independent verification of an external event.
"""

import re
from datetime import date
from decimal import Decimal, InvalidOperation
from html import escape
from urllib.parse import urlsplit

from agent.grounding import grounding_integrity, metric_label
from agent.quality import unsupported_quantities
from agent.schemas.outputs import NARRATIVE_SECTIONS

SECTION_TITLES = {
    "summary": "Резюме для руководителя",
    "company_assessment": "Профиль компании и границы оценки",
    "payment_assessment": "Наблюдаемые расчёты и финансовый контекст",
    "news_assessment": "Выводы, механизмы и возможное влияние",
    "action_plan": "План действий",
}


def claims_catalog(report):
    """Only backend-sourced company values and accepted interpretations are citable."""
    claims = {"D:scope": {"value": report.get("limitations", [])}}
    for key, evidence in report.get("company", {}).get("company_evidence", {}).items():
        if evidence.get("value") is not None:
            claims["C:" + key] = {
                name: evidence[name]
                for name in ("value", "unit", "period", "limitation")
                if name in evidence
            }
    for field in ("facts", "findings", "recommendations"):
        for item in report.get(field, []):
            claims[item["id"]] = {
                key: value
                for key, value in item.items()
                if key
                in {
                    "statement",
                    "explanation",
                    "action",
                    "rationale",
                    "kind",
                    "fact_ids",
                    "finding_ids",
                    "company_fields",
                }
            }
    return claims


def check_sources(report):
    "Audit quote containment, source dates and reference chains without network calls."
    by_id = {source["source_id"]: source for source in report.get("sources", [])}
    source_ids = [
        source["source_id"] for source in report.get("sources", []) + report.get("bank_sources", [])
    ]
    source_ids_unique = len(source_ids) == len(set(source_ids))
    as_of = date.fromisoformat(report["as_of"][:10])
    rows = []
    for fact in report.get("facts", []):
        checks = []
        for evidence in fact.get("evidence", []):
            source = by_id.get(evidence["source_id"])
            quote = " ".join(evidence.get("quote", "").split())
            exists = bool(source)
            contained = bool(
                quote
                and source
                and any(
                    quote in " ".join((source.get(key) or "").split()) for key in ("title", "text")
                )
            )
            dates = []
            for field in ("published_at", "available_at"):
                value = source.get(field) if source else None
                if value:
                    try:
                        dates.append(date.fromisoformat(value[:10]) <= as_of)
                    except (ValueError, TypeError):
                        dates.append(False)
            checks.append(
                {
                    "source_id": evidence["source_id"],
                    "source_exists": exists,
                    "quote_supported": contained,
                    "date_valid": all(dates) if dates else None,
                    "title_only": not bool(source and source.get("text")),
                    "excerpt_truncated": bool(source and source.get("text_truncated")),
                    "quote": evidence.get("quote", ""),
                }
            )
        supported = bool(checks) and all(
            item["source_exists"] and item["quote_supported"] and item["date_valid"] is not False
            for item in checks
        )
        rows.append(
            {
                "fact_id": fact["id"],
                "statement": fact["statement"],
                "verdict": "source_supported" if supported else "unsupported",
                "checks": checks,
                "independent_verification": False,
            }
        )
    valid_facts = {row["fact_id"] for row in rows if row["verdict"] == "source_supported"}
    company_evidence = report.get("company", {}).get("company_evidence", {})
    available_fields = (
        set(company_evidence)
        if "company_evidence" in report.get("company", {})
        else {key for key, value in report.get("company", {}).items() if value is not None}
    )
    valid_findings = {
        item["id"]
        for item in report.get("findings", [])
        if set(item.get("fact_ids", [])) <= valid_facts
        and bool(item.get("company_fields"))
        and set(item["company_fields"]) <= available_fields
    }
    chains_valid = all(
        bool(item.get("finding_ids")) and set(item.get("finding_ids", [])) <= valid_findings
        for item in report.get("recommendations", [])
    ) and len(valid_findings) == len(report.get("findings", []))
    company = report.get("company", {})
    company_checks = []
    for key, evidence in company.get("company_evidence", {}).items():
        value = company
        for part in key.split("."):
            if isinstance(value, dict):
                value = value.get(part)
            elif isinstance(value, (list, tuple)) and part.isdecimal() and int(part) < len(value):
                value = value[int(part)]
            else:
                value = None
        company_checks.append(
            {"field": key, "value_matches_context": value == evidence.get("value")}
        )
    company_supported = all(item["value_matches_context"] for item in company_checks)
    grounding_errors = grounding_integrity(report)
    bank_by_id = {source["source_id"]: source for source in report.get("bank_sources", [])}
    bank_checks = [
        {
            "finding_id": item["id"],
            "source_id": evidence["source_id"],
            "quote_supported": " ".join(evidence["quote"].split())
            in " ".join(bank_by_id.get(evidence["source_id"], {}).get("text", "").split()),
            "quote": evidence["quote"],
        }
        for item in report.get("findings", [])
        for evidence in item.get("grounding", {}).get("draft", {}).get("bank_evidence", [])
    ]
    return {
        "method": "provided_source_quotes_and_dates_plus_reference_chains",
        "independent_verification": False,
        "explanation": (
            "Проверены цитаты, даты и связи выводов. Независимая проверка событий"
            " по другим источникам не выполнялась."
        ),
        "facts": rows,
        "reference_chains_valid": chains_valid,
        "source_ids_unique": source_ids_unique,
        "analysis_issues": report.get("limitations", []),
        "company_values": company_checks,
        "bank_evidence": bank_checks,
        "grounding_errors": grounding_errors,
        "all_supported": len(valid_facts) == len(rows)
        and source_ids_unique
        and chains_valid
        and company_supported
        and not grounding_errors
        and all(check["quote_supported"] for check in bank_checks),
    }


def base_narrative(report):
    """Always useful prose with no invented personalised risk or company property."""
    company = report.get("company", {})
    has_findings = bool(report.get("findings"))
    texts = {
        "summary": (
            "Оценка ограничена доступной выборкой. Для управленческого решения "
            "важно учитывать полноту сведений и условия применимости наблюдений."
            if has_findings
            else "Подтверждённых оснований для персональных выводов недостаточно. "
            "Имеющихся сведений недостаточно для оценки последствий для компании."
        ),
        "company_assessment": (
            "Профиль отражает предоставленный срез. Отрасль и регион задают контекст, "
            "но не подтверждают конкретные операции компании."
            if company.get("company_evidence")
            else "Достоверных сведений о компании недостаточно. "
            "Достоверность профиля требует уточнения."
        ),
        "payment_assessment": (
            "Доступные платежи отражают только наблюдаемую выборку. "
            "Их разность не является прибылью; "
            "без сопоставимого временного ряда нельзя оценить динамику."
            if company.get("payment_stats")
            else "Платёжная статистика недоступна: оценить объём и структуру "
            "наблюдаемых расчётов в этом запуске нельзя."
        ),
        "news_assessment": (
            "Доступные публикации дают ограниченный контекст внешних событий. "
            "Само упоминание отрасли не устанавливает последствий для компании."
            if report.get("facts")
            else "Подтверждённых новостных фактов в этом запуске нет. "
            "Выводы по профилю, если они есть, имеют отдельные основания."
        ),
        "action_plan": (
            "До принятия решения необходимо учитывать условия применимости оценки. "
            "Полный план действий требует завершения подготовки аналитического текста."
            if report.get("recommendations")
            else "Оснований для персональных действий недостаточно. Для продолжения анализа "
            "нужно устранить указанные пробелы исходных данных."
        ),
    }
    result = {key: {"text": text, "references": ["D:scope"]} for key, text in texts.items()}
    if report.get("pipeline") == "grounded" and has_findings:
        first = next(
            (
                item
                for item in report["findings"]
                if item["grounding"]["draft"].get("scope") == "synthesis"
            ),
            report["findings"][0],
        )
        result["summary"] = {
            "text": first["grounding"]["draft"]["inference"],
            "references": [first["id"]],
        }
    if report.get("pipeline") == "grounded":
        facts = {item["id"]: item for item in report.get("facts", [])}
        news, payments = [], []
        for item in report.get("findings", []):
            event = " ".join(facts[fid]["statement"] for fid in item["fact_ids"] if fid in facts)
            paragraph = {
                "text": (event + " " + item["explanation"]).strip(),
                "id": item["id"],
            }
            (news if item["fact_ids"] else payments).append(paragraph)
        for section, paragraphs in (("news_assessment", news), ("payment_assessment", payments)):
            if paragraphs:
                result[section] = {
                    "text": "\n\n".join(item["text"] for item in paragraphs),
                    "references": [item["id"] for item in paragraphs],
                }
        actions = report.get("recommendations", [])
        if actions:
            result["action_plan"] = {
                "text": "\n\n".join(item["action"] for item in actions),
                "references": [item["id"] for item in actions],
            }
    return result


def approve_narrative(report, draft, review):
    "Reject unknown references, unsupported added numbers/markup and unapproved prose."
    claims = claims_catalog(report)
    result = base_narrative(report)
    checks = []
    allowed = set(review.get("approved_sections", []))
    accepted_texts = []
    for key in NARRATIVE_SECTIONS:
        paragraph = draft.get(key, {})
        text = paragraph.get("text", "")
        refs = paragraph.get("references", [])
        issues = []
        if key not in allowed:
            issues.append("not_approved_by_editorial_reviewer")
        if not refs or not set(refs) <= set(claims):
            issues.append("unknown_or_missing_references")
        if re.search(r"https?://|<[^>]+>", text):
            issues.append("urls_or_markup_in_prose")
        if re.search(r"\b(?:[FIR]\d+|[CDM]:[a-z_][a-z_.0-9]*)\b", text):
            issues.append("service_information_in_prose")
        cited_fields = {ref[2:] for ref in refs if ref.startswith("C:")}
        cited_findings = set(refs)
        cited_facts = set(refs)
        for recommendation in report.get("recommendations", []):
            if recommendation["id"] in refs:
                cited_findings.update(recommendation["finding_ids"])
        for finding in report.get("findings", []):
            if finding["id"] in cited_findings:
                cited_fields.update(finding["company_fields"])
                cited_facts.update(finding["fact_ids"])
        if unsupported_quantities(
            {
                "explanation": text,
                "company_fields": list(cited_fields),
                "fact_ids": list(cited_facts),
            },
            report.get("company", {}),
            report.get("facts", []),
        ):
            issues.append("unsupported_numeric_quantity")
        if re.search(
            r"\b(?:устойчив\w*|стабильн\w*)\s+(?:наблюдаем\w*\s+)?"
            r"(?:плат[её]ж\w*\s+)?(?:активност\w*|поток\w*)",
            text,
            re.I,
        ):
            issues.append("unsupported_time_stability_claim")
        words = set(re.findall(r"[а-яёa-z]{4,}", text.casefold()))
        if words and any(
            len(words & previous) / len(words | previous) >= 0.72 for previous in accepted_texts
        ):
            issues.append("repeated_section_content")
        if len(text.strip()) < 50:
            issues.append("insufficient_prose")
        if not issues:
            result[key] = paragraph
            accepted_texts.append(words)
        checks.append({"section": key, "approved": not issues, "issues": issues})
    return result, checks


def money(value):
    if value is None or value == "":
        return "Нет данных"
    try:
        number = Decimal(str(value))
        if not number.is_finite():
            return "Нет данных"
        return format(number, ",.0f").replace(",", " ") + " ₽"
    except InvalidOperation:
        return "Нет данных"


def percent(value):
    if value is None or value == "":
        return "Не определено"
    try:
        number = Decimal(str(value))
        if not number.is_finite():
            return "Не определено"
        return f"{number * 100:.1f}".replace(".", ",") + "%"
    except InvalidOperation:
        return "Не определено"


def safe_url(value):
    if re.fullmatch(r"/api/v1/bank-materials/[A-Za-z0-9_-]+/(?:#page=\d+)?", value or ""):
        return value
    try:
        parts = urlsplit(value or "")
    except ValueError:
        return ""
    return (
        value if parts.scheme in {"https", "http"} and parts.netloc and not parts.username else ""
    )


def public_limitations(report):
    """Business-facing caveats; detailed role diagnostics remain in the JSON bundle."""
    company = report.get("company", {})
    items = []
    if not company.get("company_evidence"):
        items.append(
            "Достоверный профиль компании недоступен. "
            "Персональная оценка требует уточнения исходных сведений."
        )
    if not company.get("provenance", {}).get("profile_as_of"):
        items.append("Дата актуальности профиля не предоставлена.")
    period = company.get("period", {})
    if not period.get("payment_period_end"):
        items.append(
            "Конец платёжного периода неизвестен. Платежи выборки нельзя годизировать "
            "или напрямую сопоставлять с годовой выручкой."
        )
    stats = company.get("payment_stats", {})
    for side, title in (("in", "входящих"), ("out", "исходящих")):
        coverage = stats.get(side + "_profile_coverage")
        if coverage is not None and Decimal(str(coverage)) < 1:
            items.append(
                f"Профили контрагентов покрывают {percent(coverage)} объёма {title} платежей. "
                "Состав остальных участников по имеющимся сведениям не установлен."
            )
    if any(not source.get("text") for source in report.get("sources", [])):
        items.append(
            "Для части публикаций доступен только заголовок; "
            "детали событий по этим материалам не подтверждены."
        )
    if "Часть выводов отклонена при проверке." in report.get("limitations", []):
        items.append(
            "Часть исходных интерпретаций не вошла в одобренные выводы. "
            "Причины и журнал проверки сохранены в JSON-комплекте."
        )
    if report.get("bank_sources"):
        items.append(
            "Аналитика банка приведена отдельными датированными фрагментами, а не полным обзором. "
            "Её макроэкономические выводы не являются персональной оценкой этой компании. "
            "Содержание публикаций не подтверждено независимым расследованием."
        )
    else:
        items.append(
            "Сопоставление с независимыми публикациями и аналитикой банка не выполнялось. "
            "Отчёт не представляет позицию банка."
        )
    return items


def evidence_links(report, references):
    """Follow recommendation → finding → fact → source for visible citations."""
    claims = {
        item["id"]: item
        for collection in ("facts", "findings", "recommendations")
        for item in report.get(collection, [])
    }
    pending, visited, source_ids = list(references), set(), set()
    while pending:
        ref = pending.pop()
        if ref in visited:
            continue
        visited.add(ref)
        item = claims.get(ref, {})
        pending.extend(item.get("finding_ids", []))
        pending.extend(item.get("fact_ids", []))
        source_ids.update(e["source_id"] for e in item.get("evidence", []))
        source_ids.update(
            e["source_id"]
            for e in item.get("grounding", {}).get("draft", {}).get("bank_evidence", [])
        )
    return [
        {
            "text": "Основание: " + source.get("source_name", "Источник") + ": " + source["title"],
            "url": safe_url(source.get("url") or source.get("source_link")),
        }
        for source in report.get("sources", []) + report.get("bank_sources", [])
        if source["source_id"] in source_ids
    ]


def card_evidence_table(card):
    observations = card["grounding"]["observations"]
    rows = [
        [item["label"], item["text"].removeprefix(item["label"] + ": ")] for item in observations
    ]
    covered = {key for item in observations for key in item["company_fields"]}
    labels = {
        "workers": "Численность по профилю",
        "trade_countries": "Страны внешней торговли по профилю",
        "has_factoring": "Отметка факторинга",
        "has_salary_project": "Отметка зарплатного проекта",
    }
    for key, evidence in card.get("company_evidence", {}).items():
        if key in covered:
            continue
        value = evidence["value"]
        if isinstance(value, bool):
            value = "да" if value else "нет"
        elif isinstance(value, list):
            value = ", ".join(map(str, value)) or "не указаны"
        elif evidence.get("unit") == "RUB" or key == "revenue":
            value = money(value)
        rows.append(
            [metric_label(key) or labels.get(key, "Дополнительный признак профиля"), str(value)]
        )
    return {"headers": ["Основание в данных компании", "Значение"], "rows": rows} if rows else None


def bank_paragraphs(report, draft):
    result = []
    if draft.get("bank_view"):
        result.append(
            {
                "text": "Применение аналитики банка к компании — вывод ИИ-аналитика: "
                + draft["bank_view"],
                "references": [],
            }
        )
    return result


def expert_document_sections(report):
    """Render canonical opinions and strategy verbatim; no generative editor."""
    facts = {item["id"]: item for item in report.get("facts", [])}
    sources = {item["source_id"]: item for item in report.get("sources", [])}
    blocks = []
    strategies = report.get("strategy_cards", [])
    if not strategies:
        blocks.append(
            {
                "id": "strategy",
                "title": "Инсайты и возможности",
                "paragraphs": [
                    {
                        "text": "Отдельных подтверждённых стратегических инсайтов пока нет.",
                        "references": [],
                    }
                ],
                "table": None,
                "items": [],
            }
        )
    for index, card in enumerate(strategies, 1):
        draft = card["grounding"]["draft"]
        blocks.append(
            {
                "id": "strategy-" + card["id"],
                "title": f"Стратегический инсайт {index}",
                "paragraphs": [
                    {"text": label + draft[field], "references": []}
                    for field, label in (
                        ("inference", ""),
                        ("alternative", "Альтернативный сценарий: "),
                        ("decision", "Решение: "),
                        ("verification", "Проверка: "),
                    )
                ],
                "table": card_evidence_table(card),
                "items": [
                    {"text": "Экспертное основание " + str(i), "url": "#expert-" + ref}
                    for i, ref in enumerate(draft["expert_ids"], 1)
                ]
                + evidence_links(report, [card["id"]]),
            }
        )
    for block, card in zip(blocks, strategies, strict=False):
        block["paragraphs"].extend(bank_paragraphs(report, card["grounding"]["draft"]))
    for index, card in enumerate(report.get("expert_cards", []), 1):
        draft = card["grounding"]["draft"]
        linked = [facts[fid] for fid in card["fact_ids"] if fid in facts]
        source = next((sources[e["source_id"]] for fact in linked for e in fact["evidence"]), {})
        paragraphs = []
        if linked:
            paragraphs.append(
                {
                    "text": "Что произошло: " + " ".join(fact["statement"] for fact in linked),
                    "references": [],
                }
            )
        paragraphs.extend(
            {"text": label + draft[field], "references": []}
            for field, label in (
                ("inference", "Экспертное мнение для компании: "),
                ("alternative", "Альтернативный сценарий: "),
                ("decision", "Решение: "),
                ("verification", "Проверка: "),
            )
        )
        paragraphs.extend(bank_paragraphs(report, draft))
        table = card_evidence_table(card)
        blocks.append(
            {
                "id": "expert-" + card["id"],
                "title": source.get("title", f"Экспертное мнение {index}"),
                "paragraphs": paragraphs,
                "table": table,
                "items": evidence_links(report, [card["id"]]),
            }
        )
    all_cards = report.get("strategy_cards", []) + report.get("expert_cards", [])
    by_block = {
        ("strategy-" if card in strategies else "expert-") + card["id"]: card for card in all_cards
    }
    for block in blocks:
        takeaway = (
            by_block.get(block["id"], {})
            .get("grounding", {})
            .get("draft", {})
            .get("client_takeaway")
        )
        if takeaway:
            block["paragraphs"].insert(
                0, {"text": "Персональный вывод: " + takeaway, "references": []}
            )
    bank_by_id = {source["source_id"]: source for source in report.get("bank_sources", [])}
    quotes = list(
        dict.fromkeys(
            (e["source_id"], e["quote"])
            for card in all_cards
            for e in card["grounding"]["draft"].get("bank_evidence", [])
        )
    )
    if quotes:
        blocks.insert(
            0,
            {
                "id": "alfa-bank-analysis",
                "title": "Аналитика Альфа-Банка",
                "paragraphs": [
                    {
                        "text": bank_by_id[sid]["title"]
                        + " · "
                        + (
                            bank_by_id[sid].get("date_label")
                            or bank_by_id[sid]["published_at"][:10]
                        )
                        + " · стр. "
                        + str(bank_by_id[sid]["page"])
                        + ": «"
                        + quote
                        + "»",
                        "references": [],
                    }
                    for sid, quote in quotes
                ]
                + [
                    {
                        "text": (
                            "Выше — цитаты банка. Персональные выводы ниже сформированы "
                            "ИИ-аналитиком и не являются индивидуальным заключением "
                            "Альфа-Банка по компании."
                        ),
                        "references": [],
                    }
                ],
                "table": None,
                "items": [
                    {
                        "text": "Оригинал: " + bank_by_id[sid]["title"],
                        "url": safe_url(bank_by_id[sid].get("url")),
                    }
                    for sid in dict.fromkeys(s for s, _ in quotes)
                ],
            },
        )
    blocks.append(
        {
            "id": "limitations",
            "title": "Основания и границы оценки",
            "paragraphs": [
                {
                    "text": "Экспертные мнения и стратегические инсайты сформированы моделью "
                    "по указанным источникам и профилю клиента. "
                    + (
                        "Позиция банка приведена только в датированных цитатах."
                        if report.get("bank_sources")
                        else "Позиция банка не представлена."
                    ),
                    "references": [],
                }
            ],
            "table": None,
            "items": public_limitations(report),
        }
    )
    return blocks


def document_sections(report, narrative, fact_check):
    """Publish the writer's synthesis; evidence and diagnostics stay in the bundle."""
    if report.get("analysis_mode") == "expert_cards":
        return expert_document_sections(report)
    blocks = []
    for key in NARRATIVE_SECTIONS:
        blocks.append(
            {
                "id": key,
                "title": SECTION_TITLES[key],
                "paragraphs": [
                    {"text": text.strip(), "references": narrative[key]["references"]}
                    for text in re.split(r"\n\s*\n", narrative[key]["text"])
                    if text.strip()
                ],
                "table": None,
                "items": evidence_links(report, narrative[key]["references"]),
            }
        )
    sources = [
        {
            "text": source.get("source_name", "Источник") + ": " + source["title"],
            "url": safe_url(source.get("url") or source.get("source_link")),
        }
        for source in report.get("sources", [])
    ]
    if sources:
        blocks.append(
            {
                "id": "sources",
                "title": "Источники",
                "paragraphs": [],
                "table": None,
                "items": sources,
            }
        )
    return blocks


def reference_labels(references):
    """Readable evidence labels; exact machine identifiers remain in JSON."""
    labels = []
    for reference in references:
        if reference == "D:scope":
            label = "Ограничения данных"
        elif reference.startswith("C:payment_stats."):
            label = "Платёжные показатели"
        elif reference.startswith("C:group_stats.") or reference == "C:group_id":
            label = "Сведения о группе"
        elif reference.startswith("C:"):
            label = {
                "revenue": "Выручка",
                "workers": "Численность",
                "region": "Регион",
                "okved_code": "Основная деятельность",
                "okved_name": "Основная деятельность",
                "has_foreign_trade": "Отметка внешнеторговой деятельности",
            }.get(reference[2:], "Профиль компании")
        else:
            label = (
                {"F": "Факт", "I": "Вывод", "R": "Рекомендация"}.get(reference[:1], "Основание")
                + " "
                + reference
            )
        if label not in labels:
            labels.append(label)
    return labels


def render_markdown(title, blocks):
    lines = [f"# {title}", "", "## Оглавление", ""]
    lines += [f"- [{block['title']}](#{block['id']})" for block in blocks]
    for block in blocks:
        lines += ["", f'<a id="{block["id"]}"></a>', f"## {block['title']}", ""]
        for item in block["paragraphs"]:
            lines += [item["text"], ""]
            if item["references"]:
                lines += ["Основания: " + ", ".join(reference_labels(item["references"])) + ".", ""]
        if block["table"]:
            table = block["table"]

            def cell(value):
                return str(value).replace("|", "\\|").replace("\n", " ")

            lines += [
                "| " + " | ".join(map(cell, table["headers"])) + " |",
                "| " + " | ".join("---" for _ in table["headers"]) + " |",
            ]
            lines += ["| " + " | ".join(map(cell, row)) + " |" for row in table["rows"]]
            lines.append("")
        for item in block["items"]:
            if isinstance(item, dict):
                lines.append(
                    f"- [{item['text']}]({item['url']})" if item["url"] else "- " + item["text"]
                )
            else:
                lines.append("- " + item)
    return "\n".join(lines) + "\n"


STYLE = """
:root{color-scheme:light;
font-family:system-ui,-apple-system,Segoe UI,sans-serif;
color:#202735;
background:#edf0f4}

*{box-sizing:border-box}
body{margin:0;
line-height:1.7}
main{max-width:1050px;
margin:40px auto;
background:white;
padding:60px;
box-shadow:0 14px 60px #14213212;
border-radius:18px}

header{border-top:6px solid #e53935;
padding-top:24px}
h1{font-size:36px;
line-height:1.2;
letter-spacing:-.8px}
h2{margin-top:42px;
font-size:23px;
color:#192b46}
p{margin:16px 0}
a{color:#164e86;
overflow-wrap:anywhere}
.meta,.refs{color:#607080;
font-size:13px}
.badge{display:inline-block;
background:#fff2dc;
color:#75500c;
padding:5px 14px;
border-radius:20px;
font-size:13px}
nav{background:#f5f7fa;
border:1px solid #e4e9ef;
border-radius:12px;
padding:22px;
margin-top:24px}
nav ol{margin:0;
padding-left:22px}
table{width:100%;
border-collapse:collapse;
margin:20px 0;
font-size:14px}
th{text-align:left;
background:#f1f4f8;
color:#253958}
td,th{padding:12px;
border-bottom:1px solid #e4e9ef;
vertical-align:top}
tr:nth-child(even) td{background:#fafbfc}
.scroll{overflow-x:auto}
section{scroll-margin-top:24px}
li{margin:8px 0}
footer{border-top:1px solid #e4e9ef;
margin-top:36px;
padding-top:18px;
font-size:12px;
color:#657387}

@media(max-width:720px){main{margin:0;
padding:24px;
border-radius:0}
h1{font-size:28px}
}

@media print{body{background:white}
main{box-shadow:none;
margin:0;
padding:0;
max-width:none}
h2{break-after:avoid}
tr,p{break-inside:avoid}
nav{break-after:page}
a{color:inherit}
main{font-size:11pt}
}

"""


def render_html(title, report, blocks):
    def esc(value):
        return escape(str(value), quote=True)

    parts = [
        '<!doctype html><html lang="ru"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>{esc(title)}</title><style>{STYLE}"
        ".bank-analysis { border: 2px solid #ef3124; border-radius: 16px; "
        "padding: 24px; background: #fff8f7; }</style></head><body><main>",
        f'<header><p class="meta">БИЗНЕС-АНАЛИТИКА · {esc(report["as_of"][:10])}</p>'
        f"<h1>{esc(title)}</h1>",
        '<span class="badge">'
        + ("Анализ с ограничениями" if report.get("limitations") else "Анализ подготовлен")
        + "</span></header>",
        '<nav aria-label="Оглавление"><strong>Содержание отчёта</strong><ol>',
    ]
    parts += [f'<li><a href="#{block["id"]}">{esc(block["title"])}</a></li>' for block in blocks]
    parts.append("</ol></nav>")
    for block in blocks:
        style = ' class="bank-analysis"' if block["id"] == "alfa-bank-analysis" else ""
        parts.append(f'<section id="{block["id"]}"{style}><h2>{esc(block["title"])}</h2>')
        for item in block["paragraphs"]:
            parts.append(f"<p>{esc(item['text'])}</p>")
            if item["references"]:
                parts.append(
                    '<p class="refs">Основания: '
                    + esc(", ".join(reference_labels(item["references"])))
                    + "</p>"
                )
        if block["table"]:
            table = block["table"]
            parts.append(
                '<div class="scroll"><table><thead><tr>'
                + "".join(f"<th>{esc(x)}</th>" for x in table["headers"])
                + "</tr></thead><tbody>"
            )
            parts += [
                "<tr>" + "".join(f"<td>{esc(x)}</td>" for x in row) + "</tr>"
                for row in table["rows"]
            ]
            parts.append("</tbody></table></div>")
        if block["items"]:
            parts.append("<ul>")
            for item in block["items"]:
                if isinstance(item, dict):
                    value = (
                        f'<a href="{esc(item["url"])}" rel="noopener noreferrer">'
                        f"{esc(item['text'])}</a>"
                        if item["url"]
                        else esc(item["text"])
                    )
                else:
                    value = esc(item)
                parts.append("<li>" + value + "</li>")
            parts.append("</ul>")
        parts.append("</section>")
    parts.append("</main></body></html>")
    return "".join(parts)


def publish(report, draft=None, editorial_review=None):
    "Attach a complete publication and transparent fact-check to an analysis object."
    fact_check = check_sources(report)
    if not fact_check["all_supported"]:
        raise ValueError("Нельзя публиковать отчёт с неподтверждёнными цитатами или ссылками.")
    review = editorial_review or {"approved_sections": [], "issues": []}
    narrative, checks = approve_narrative(report, draft or {}, review)
    blocks = document_sections(report, narrative, fact_check)
    title = f"Аналитический отчёт · {report['company_id']}"
    final = {
        "title": title,
        "language": "ru",
        "ready": True,
        "synthesis_ready": all(item["approved"] for item in checks),
        "editorial_status": "model_checked"
        if all(x["approved"] for x in checks)
        else "mixed"
        if any(x["approved"] for x in checks)
        else "deterministic_fallback",
        "narrative": narrative,
        "editorial_checks": checks,
        "editorial_review": review,
        "editorial_draft": draft or {},
        "markdown": render_markdown(title, blocks),
        "html": render_html(title, report, blocks),
    }
    if report.get("analysis_mode") == "expert_cards":
        final["editorial_status"] = "canonical_cards"
        final["synthesis_ready"] = bool(report.get("strategy_cards"))
        final["editorial_checks"] = []
    report["final_report"] = final
    report["fact_check"] = fact_check
    return report

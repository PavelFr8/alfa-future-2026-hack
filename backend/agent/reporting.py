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

from agent.schemas.outputs import NARRATIVE_SECTIONS

SECTION_TITLES = {
    "summary": "Резюме для руководителя",
    "company_assessment": "Профиль компании и границы оценки",
    "payment_assessment": "Наблюдаемые расчёты и финансовый контекст",
    "news_assessment": "Отраслевые события и возможное влияние",
    "action_plan": "План действий",
}


def claims_catalog(report):
    """Only backend-sourced company values and accepted interpretations are citable."""
    claims = {"D:scope": {"value": report.get("limitations", [])}}
    for key, evidence in report.get("company", {}).get("company_evidence", {}).items():
        if evidence.get("value") is not None:
            claims["C:" + key] = {"value": evidence["value"]}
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
                }
            }
    return claims


def check_sources(report):
    "Audit quote containment, source dates and reference chains without network calls."
    by_id = {source["source_id"]: source for source in report.get("sources", [])}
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
    valid_findings = {
        item["id"]
        for item in report.get("findings", [])
        if item.get("fact_ids") and set(item.get("fact_ids", [])) <= valid_facts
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
            value = value.get(part) if isinstance(value, dict) else None
        company_checks.append(
            {"field": key, "value_matches_context": value == evidence.get("value")}
        )
    company_supported = all(item["value_matches_context"] for item in company_checks)
    return {
        "method": "provided_source_quotes_and_dates_plus_reference_chains",
        "independent_verification": False,
        "explanation": (
            "Проверены цитаты, даты и связи выводов. Независимая проверка событий"
            " по другим источникам не выполнялась."
        ),
        "facts": rows,
        "reference_chains_valid": chains_valid,
        "analysis_issues": report.get("limitations", []),
        "company_values": company_checks,
        "all_supported": len(valid_facts) == len(rows) and chains_valid and company_supported,
    }


def base_narrative(report):
    """Always useful prose with no invented personalised risk or company property."""
    company = report.get("company", {})
    known = bool(company.get("company_evidence"))
    findings = report.get("findings", [])
    personalised = [item for item in findings if item.get("kind") in {"risk", "opportunity"}]
    summary = (
        "Доступные сведения позволяют описать профиль компании и наблюдаемые "
        "связи, но не заменяют полную оценку её финансового положения. "
    ) + (
        (
            "Ниже приведены одобренные выводы с основаниями и действиями. Их "
            "применимость ограничена предоставленными источниками."
        )
        if personalised
        else (
            "Прямая связь найденных новостей с результатами компании не "
            "подтверждена. Решения следует начинать с проверки применимости "
            "отраслевых событий к реальным операциям."
        )
    )
    return {
        "summary": {"text": summary, "references": ["D:scope"]},
        "company_assessment": {
            "text": (
                (
                    "Профиль компании приведён по предоставленному срезу. Отрасль и "
                    "регион помогают выбрать контекст анализа, но не доказывают "
                    "конкретные маршруты, виды грузов или структуру клиентов. Отметки "
                    "продуктов отражают источник, а не полную картину обязательств "
                    "компании."
                )
                if known
                else (
                    "Достоверных сведений о компании недостаточно. Сначала необходимо "
                    "подтвердить юридическое лицо, основной вид деятельности, географию "
                    "операций и доступность финансовых данных. До этого персональные "
                    "выводы не формируются."
                )
            ),
            "references": ["D:scope"],
        },
        "payment_assessment": {
            "text": (
                (
                    "Таблица показывает расчёты, наблюдаемые в предоставленной выборке. "
                    "Разность входящих и исходящих сумм не является прибылью, убытком или"
                    " доказательством кассового разрыва. При неизвестном конце периода "
                    "потоки нельзя годизировать или напрямую сопоставлять с годовой "
                    "выручкой. Покрытие профилями ограничивает интерпретацию состава "
                    "контрагентов."
                )
                if company.get("payment_stats")
                else (
                    "Платёжная статистика недоступна. Оценить обороты, концентрацию "
                    "контрагентов и устойчивость расчётов по текущим сведениям нельзя. "
                    "Для продолжения нужны период наблюдения и согласованная выгрузка "
                    "платежей."
                )
            ),
            "references": ["D:scope"],
        },
        "news_assessment": {
            "text": (
                (
                    "В разделе ниже отделены утверждения источников от интерпретаций их "
                    "возможного влияния. Нейтральные выводы описывают отраслевой фон и не"
                    " подтверждают ущерб либо выгоду для компании. Для материалов без "
                    "полного текста оценка ограничена заголовком."
                )
                if report.get("facts")
                else (
                    "В этом запуске не получены новостные факты, достаточные для "
                    "персональных выводов. Это не означает отсутствия рисков или событий:"
                    " необходимо уточнить поисковый контекст и получить доступные тексты "
                    "релевантных публикаций."
                )
            ),
            "references": ["D:scope"],
        },
        "action_plan": {
            "text": (
                "Одобренные рекомендации приведены отдельно и связаны с проверенными "
                "выводами. Начать следует с уточнения фактических направлений бизнеса"
                " и качества исходных данных; затем проверить применимость каждого "
                "внешнего события. Общие задачи по сбору данных ниже не являются "
                "утверждением о наличии конкретной проблемы у компании."
            ),
            "references": ["D:scope"],
        },
    }


def approve_narrative(report, draft, review):
    "Reject unknown references, unsupported added numbers/markup and unapproved prose."
    claims = claims_catalog(report)
    result = base_narrative(report)
    checks = []
    allowed = set(review.get("approved_sections", []))
    for key in NARRATIVE_SECTIONS:
        paragraph = draft.get(key, {})
        text = paragraph.get("text", "")
        refs = paragraph.get("references", [])
        issues = []
        if key not in allowed:
            issues.append("not_approved_by_editorial_reviewer")
        if not refs or not set(refs) <= set(claims):
            issues.append("unknown_or_missing_references")
        if re.search(r"\d|https?://|<[^>]+>", text):
            issues.append("numbers_urls_or_markup_in_prose")
        if re.search(
            r"\b(?:устойчив\w*|стабильн\w*)\s+(?:наблюдаем\w*\s+)?"
            r"(?:плат[её]ж\w*\s+)?(?:активност\w*|поток\w*)",
            text,
            re.I,
        ):
            issues.append("unsupported_time_stability_claim")
        if len(text.strip()) < 50:
            issues.append("insufficient_prose")
        if not issues:
            result[key] = paragraph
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
    items.append(
        "Сопоставление с независимыми публикациями и аналитикой банка не выполнялось. "
        "Отчёт не представляет позицию банка."
    )
    return items


def document_sections(report, narrative, fact_check):
    "Presentation tree shared by both renderers; no model-authored HTML is executed."
    company = report.get("company", {})
    stats = company.get("payment_stats", {})
    blocks = []

    def section(key, title, paragraphs=None, table=None, items=None):
        blocks.append(
            {
                "id": key,
                "title": title,
                "paragraphs": paragraphs or [],
                "table": table,
                "items": items or [],
            }
        )

    def paragraph(key):
        item = narrative[key]
        return [{"text": item["text"], "references": item.get("references", [])}]

    section("summary", SECTION_TITLES["summary"], paragraph("summary"))
    section(
        "company",
        SECTION_TITLES["company_assessment"],
        paragraph("company_assessment"),
        {
            "headers": ["Показатель", "Значение"],
            "rows": [
                ["Компания", report["company_id"]],
                ["Регион", company.get("region") or "Нет данных"],
                ["Основная деятельность", company.get("okved_name") or "Нет данных"],
                ["ОКВЭД", company.get("okved_code") or "Нет данных"],
                ["Выручка за 2025 год", money(company.get("revenue"))],
                ["Численность по источнику", company.get("workers") or "Нет данных"],
                [
                    "Статус группы",
                    {
                        "confirmed_large": "Крупная группа подтверждена",
                        "below_threshold_on_provided_members": (
                            "Ниже порога по предоставленным участникам"
                        ),
                    }.get(company.get("group_status"), "Недостаточно данных"),
                ],
            ],
        },
    )
    rows = [
        ["Входящие платежи выборки", money(stats.get("in_total"))],
        ["Исходящие платежи выборки", money(stats.get("out_total"))],
        ["Разность наблюдаемых потоков (не прибыль)", money(stats.get("observed_net_flow"))],
        [
            "Число плательщиков / получателей",
            f"{stats.get('in_counterparties', 'Нет данных')} / "
            f"{stats.get('out_counterparties', 'Нет данных')}",
        ],
        [
            "Покрытие профилями: входящие / исходящие",
            f"{percent(stats.get('in_profile_coverage'))} / "
            f"{percent(stats.get('out_profile_coverage'))}",
        ],
        ["Доля крупнейшего получателя", percent(stats.get("out_top1_share"))],
        ["Доля трёх крупнейших получателей", percent(stats.get("out_top3_share"))],
        [
            "Конец платёжного периода",
            company.get("period", {}).get("payment_period_end") or "Не предоставлен",
        ],
    ]
    section(
        "payments",
        SECTION_TITLES["payment_assessment"],
        paragraph("payment_assessment"),
        {"headers": ["Показатель", "Значение"], "rows": rows},
    )
    findings = [
        {"text": item["explanation"], "references": [item["id"]]}
        for item in report.get("findings", [])
    ]
    section("news", SECTION_TITLES["news_assessment"], paragraph("news_assessment") + findings)
    actions = [
        {"text": item["action"] + " Обоснование: " + item["rationale"], "references": [item["id"]]}
        for item in report.get("recommendations", [])
    ]
    if not actions:
        actions = [
            {
                "text": (
                    "Персональные рекомендации не одобрены. Используйте приведённый ниже "
                    "порядок уточнения данных."
                ),
                "references": [],
            }
        ]
    section(
        "actions",
        SECTION_TITLES["action_plan"],
        paragraph("action_plan") + actions,
        items=[
            (
                "Ближайшие рабочие дни: подтвердить географию, направления и виды "
                "операций компании. Предлагаемый участник — коммерческая служба."
            ),
            (
                "После получения выгрузки: уточнить период платежей и состав "
                "крупнейших контрагентов. Предлагаемый участник — финансовая служба."
            ),
            (
                "После уточнения данных: повторно оценить применимость найденных "
                "событий. Это общий порядок проверки, а не подтверждение наличия "
                "проблемы."
            ),
        ],
    )
    fact_rows = []
    for row in fact_check["facts"]:
        checks = row["checks"]
        scope = (
            "Только заголовок"
            if checks and all(x["title_only"] for x in checks)
            else "Доступный текст / фрагмент"
        )
        fact_rows.append(
            [
                row["fact_id"],
                row["statement"],
                "Цитата подтверждена"
                if row["verdict"] == "source_supported"
                else "Не подтверждено",
                scope,
                "Не выполнялась",
            ]
        )
    section(
        "factcheck",
        "Фактчек и проверка обоснования",
        [{"text": fact_check["explanation"], "references": []}],
        {
            "headers": [
                "ID",
                "Утверждение источника",
                "Проверка по материалу",
                "Глубина источника",
                "Независимая проверка",
            ],
            "rows": fact_rows or [["—", "Нет одобренных новостных фактов", "—", "—", "—"]],
        },
    )
    section(
        "limitations",
        "Ограничения и недостающие сведения",
        items=public_limitations(report),
    )
    source_items = []
    for source in report.get("sources", []):
        source_items.append(
            {
                "text": (
                    f"{source.get('source_name', 'Источник')}: {source['title']} · "
                    f"{source.get('published_at', '')[:10]}"
                ),
                "url": safe_url(source.get("url") or source.get("source_link")),
                "id": source["source_id"],
            }
        )
    section(
        "sources",
        "Источники",
        items=source_items or ["В этом запуске новостные источники не получены."],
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
        f"<title>{esc(title)}</title><style>{STYLE}</style></head><body><main>",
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
        parts.append(f'<section id="{block["id"]}"><h2>{esc(block["title"])}</h2>')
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
    parts.append(
        "<footer>Утверждения источников, интерпретации модели и сведения "
        "профиля разделены. Отчёт не представляет позицию банка. Для PDF "
        "используйте печать браузера.</footer></main></body></html>"
    )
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
    report["final_report"] = final
    report["fact_check"] = fact_check
    return report

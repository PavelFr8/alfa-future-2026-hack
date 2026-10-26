"""A bounded, reviewed answer to the actual question; canonical cards stay immutable."""

import logging
import re
from datetime import date
from decimal import Decimal

from rest_framework import serializers

from agent.orchestrator import model_company
from agent.quality import QUANTITY, quantity_text, unsupported_quantities
from agent.schemas.outputs import Evidence, StrictSerializer, identifiers

from ..application.progress import StepStatus
from .summary_answers import answer_from_summary

logger = logging.getLogger(__name__)
# Модель обычно исправляет замечание со второй попытки; третья — запас, чтобы подсказанный
# вопрос не падал из-за одной лишней цифры.
ATTEMPTS = 3


class FollowupAnswer(StrictSerializer):
    answer = serializers.CharField(min_length=30, max_length=550)
    implications = serializers.ListField(child=serializers.CharField(max_length=350), max_length=3)
    actions = serializers.ListField(child=serializers.CharField(max_length=350), max_length=3)
    uncertainty = serializers.CharField(max_length=240)
    fact_ids = identifiers(allow_empty=True)
    company_fields = serializers.ListField(
        child=serializers.CharField(max_length=100), max_length=12, allow_empty=False
    )
    bank_evidence = Evidence(many=True, max_length=2)


class FollowupReview(StrictSerializer):
    approved = serializers.BooleanField()
    issues = serializers.ListField(child=serializers.CharField(max_length=500), max_length=5)


def answer_question(runner, question, progress):
    from agent.llm import AgentError

    ready = answer_from_summary(question.text, question.summary)
    if ready:
        progress.step("answer", StepStatus.DONE, "Ответ собран из проверенных выводов сводки")
        return {"text": ready}
    report = question.summary.get("expert_analysis", {})
    company = report.get("company", {})
    if not company.get("company_evidence"):
        raise AgentError("Для персонального ответа нужен проверенный профиль компании в сводке.")
    progress.check_cancelled()
    payload = {
        "question": question.text,
        "previous_user_questions": [text for role, text in question.history if role == "user"][-3:],
        "as_of": report["as_of"],
        "company": model_company(company),
        "facts": report.get("facts", []),
        "bank_sources": report.get("bank_sources", []),
        "approved_conclusions": [card["grounding"]["draft"] for card in report.get("findings", [])],
        "review": [],
        "scenario_math": rate_scenario(question.text, report),
    }
    # This is a separate run. No history of unchecked assistant assertions is reused as evidence.
    trace = []
    for client in (runner.llm, runner.review_llm):
        client.max_tokens = 2600

    current_stage = ("answer", "Разбираю вопрос и проверяю сценарий")

    def heartbeat():
        progress.check_cancelled()
        progress.step(current_stage[0], StepStatus.RUNNING, current_stage[1])

    for client in (runner.llm, runner.review_llm):
        client.before_request = heartbeat
    banks = {source["source_id"]: source for source in payload["bank_sources"]}
    for _ in range(ATTEMPTS):
        current_stage = ("answer", "Разбираю ваш вопрос и сценарий для компании")
        progress.step("answer", StepStatus.RUNNING, "Разбираю ваш вопрос и сценарий для компании")
        draft = runner._step("followup", FollowupAnswer, payload, trace)
        issues = draft_issues(draft, payload, company, question)
        if issues:
            logger.warning("Follow-up validation rejected: %s", issues)
            payload["review"] = issues
            payload["previous_draft"] = draft
            continue
        progress.step("answer", StepStatus.DONE, "Ответ сформирован")
        current_stage = ("answer-review", "Проверяю ответ и границы сценария")
        progress.step("answer-review", StepStatus.RUNNING, current_stage[1])
        review_payload = {
            key: payload[key]
            for key in ("question", "previous_user_questions", "as_of", "company", "scenario_math")
        }
        review_payload.update(
            facts=[fact for fact in payload["facts"] if fact["id"] in draft["fact_ids"]],
            bank_sources=[banks[e["source_id"]] for e in draft["bank_evidence"]],
            # Ответ может назвать материалы банка, на которые опирается сводка. Без их списка
            # ревьюер видел только процитированные и считал остальные выдуманными.
            bank_materials=bank_materials(payload["bank_sources"]),
            draft=draft,
        )
        review = runner._step("followup_reviewer", FollowupReview, review_payload, trace)
        if review["approved"] and not review["issues"]:
            progress.check_cancelled()
            progress.step("answer-review", StepStatus.DONE, "Ответ проверен")
            return {"text": render_answer(draft, payload["facts"], banks)}
        progress.step("answer-review", StepStatus.WARNING, "Уточняю ответ по замечаниям")
        logger.warning("Follow-up review rejected: %s", review["issues"])
        payload["review"] = review["issues"] or ["Ответ не прошёл проверку."]
        payload["previous_draft"] = draft
    raise AgentError("Не удалось подтвердить ответ. Уточните сценарий или условия договоров.")


def draft_issues(draft, payload, company, question):
    """Check references and quantitative claims before the independent semantic review."""
    allowed_numbers = number_literals(question.text)
    issues = []
    if not set(draft["fact_ids"]) <= {f["id"] for f in payload["facts"]}:
        issues.append("Неизвестный новостной факт.")
    if not set(draft["company_fields"]) <= set(company["company_evidence"]):
        issues.append("Неизвестный признак компании.")
    banks = {s["source_id"]: s for s in payload["bank_sources"]}
    for evidence in draft["bank_evidence"]:
        source = banks.get(evidence["source_id"], {})
        if not evidence["quote"].strip() or " ".join(evidence["quote"].split()) not in " ".join(
            source.get("text", "").split()
        ):
            issues.append("Цитата банка не подтверждена.")
    prose = " ".join(
        [draft["answer"], *draft["implications"], *draft["actions"], draft["uncertainty"]]
    )
    for sentence in re.split(r"[.!?]", prose):
        if re.search(
            r"обслуживани[ея]\s+(?:действующ\w*\s+)?кредит\w*[^.!?]{0,60}не\s+подешеве",
            sentence,
            re.I,
        ) and not re.search(r"если|может|привяз|плавающ|при условии", sentence, re.I):
            issues.append(
                "Не утверждай, что обслуживание действующего кредита не подешевеет: "
                "пауза ЦБ не определяет цену договора. Укажи условие привязки ставки "
                "или говори отдельно о риске цены нового финансирования."
            )
    cited_numbers = set(allowed_numbers)
    for fact in payload["facts"]:
        if fact["id"] in draft["fact_ids"]:
            cited_numbers.update(number_literals(fact["statement"]))
    if (
        payload["scenario_math"]
        and payload["scenario_math"]["baseline_fact_id"] in draft["fact_ids"]
    ):
        cited_numbers.add(abs(Decimal(payload["scenario_math"]["delta_pp"])))
    for evidence in draft["bank_evidence"]:
        cited_numbers.update(number_literals(evidence["quote"]))
    # A supported scalar is not enough: 22% must never authorize 22 million rubles.
    # Percentage points are checked as scalars above, not confused with relative percent.
    prose = quantity_text(prose)
    typed_matches = [
        match
        for match in QUANTITY.finditer(prose)
        if not (
            match.group(2).lower().startswith("процент")
            and re.match(r"ных\s+пункт", prose[match.end() :], re.I)
        )
    ]
    if typed_matches:
        typed_claims = " ".join(match.group() for match in typed_matches)
        extra_facts = [{"id": "_QUESTION", "evidence": [{"quote": question.text}]}]
        extra_facts.extend(
            {"id": "_BANK_" + str(index), "evidence": [{"quote": evidence["quote"]}]}
            for index, evidence in enumerate(draft["bank_evidence"])
        )
        quantity_issues = unsupported_quantities(
            {
                "explanation": typed_claims,
                "company_fields": draft["company_fields"],
                "fact_ids": draft["fact_ids"] + [fact["id"] for fact in extra_facts],
            },
            company,
            payload["facts"] + extra_facts,
        )
        issues.extend(
            "Не подтверждены сумма или единица измерения: " + value for value in quantity_issues
        )
        if not quantity_issues:
            for match in typed_matches:
                cited_numbers.update(number_literals(match.group()))
    for key in draft["company_fields"]:
        value = str(company["company_evidence"].get(key, {}).get("value", ""))
        if re.fullmatch(r"[-+]?\d+(?:[.,]\d+)?", value):
            cited_numbers.update(number_literals(value))
    # Numbered lists and proposed planning horizons are instructions, not financial claims.
    scalar_prose = re.sub(r"(?<!\w)\d+\)(?=\s)|(?:^|(?<=[:;\n]))\s*\d+\.(?=\s)", "", prose)
    for action in draft["actions"]:
        for horizon in re.finditer(
            r"\b\d+(?:\s*[–—-]\s*\d+)?\s+(?:дн(?:я|ей)|недел\w*|месяц\w*)", action
        ):
            cited_numbers.update(number_literals(horizon.group()))
    missing_numbers = number_literals(scalar_prose) - cited_numbers
    if missing_numbers:
        issues.append(
            "Не подтверждены числовые литералы: "
            + ", ".join(format(value, "f") for value in sorted(missing_numbers))
            + ". Удали их или используй точную запись из цитируемого источника. "
            "Не сокращай год и квартал (например, год до двух цифр). "
            "Числа должны быть из вопроса, цитируемого факта, "
            "точной цитаты банка или scenario_math. Не выдумывай расчёт."
        )
    if len(prose.split()) > 220 or len(prose) > 1800:
        issues.append("Сократи ответ: только прямой ответ, основные последствия и действия.")
    return issues


def bank_materials(sources):
    """Материалы банка из сводки — названия, даты и страницы, без текста."""
    materials = {}
    for source in sources:
        label = source.get("date_label") or source.get("published_at", "")[:10]
        material = materials.setdefault(
            (source.get("title", ""), label),
            {"title": source.get("title", ""), "date": label, "pages": []},
        )
        material["pages"].append(source.get("page"))
    return list(materials.values())


def render_answer(draft, facts, banks):
    lines = ["## Коротко", draft["answer"]]
    for title, items in [
        ("Что изменится для вашей компании", draft["implications"]),
        ("Что сделать", draft["actions"]),
    ]:
        if items:
            lines.extend(["", "## " + title, "\n".join("- " + text for text in items)])
    lines.extend(["", "## От чего зависит оценка", draft["uncertainty"]])
    ids = list(
        dict.fromkeys(
            e["source_id"]
            for fact in facts
            if fact["id"] in draft["fact_ids"]
            for e in fact["evidence"]
        )
    )
    if draft["bank_evidence"]:
        lines.extend(["", "## Аналитика Альфа-Банка"])
    for e in draft["bank_evidence"]:
        source = banks[e["source_id"]]
        label = source.get("date_label") or source["published_at"][:10]
        lines.extend(
            [
                "",
                f"«{e['quote']}» — {label}, стр. {source['page']}. [{e['source_id']}]",
            ]
        )
    if ids:
        lines.extend(["", "## Источники новостей", " ".join(f"[{sid}]" for sid in ids)])
    return "\n\n".join(lines)


def rate_scenario(text, report):
    if not re.search(r"\bцб\b|ключев\w*|центральн\w+\s+банк", text, re.I):
        return None
    targets = list(re.finditer(r"(\d+(?:[.,]\d+)?)\s*%", text))
    if len(targets) != 1:
        return None
    target = targets[0]
    candidates = []
    pattern = (
        r"(?:оставил|сохранил|повысил|снизил|установил)[^.!?]{0,120}"
        r"ключев\w*\s+ставк\w*[^.!?]{0,80}?(?:уровн[ея]|до)\s+"
        r"(\d+(?:[.,]\d+)?)\s*%"
    )
    as_of = date.fromisoformat(report["as_of"][:10])
    for fact in report.get("facts", []):
        statement = fact["statement"]
        for match in re.finditer(pattern, statement, re.I):
            clause = re.split(r"[.!?;]", statement[: match.start()])[-1]
            if re.search(r"\bне\s*$|\bесли\b|ожида|прогноз|планиру", clause, re.I):
                continue
            if re.search(r"\bбы\b", match.group(), re.I):
                continue
            decision_date = explicit_decision_date(statement)
            if decision_date is not None and decision_date > as_of:
                continue
            candidates.append((decision_date, fact["id"], match.group(1)))
    if not candidates:
        return None
    rates = {Decimal(value.replace(",", ".")) for _, _, value in candidates}
    if len(rates) > 1:
        # Publication time cannot date the decision described in a retrospective article.
        if any(day is None for day, _, _ in candidates):
            return None
        newest = max(day for day, _, _ in candidates)
        candidates = [candidate for candidate in candidates if candidate[0] == newest]
        if len({Decimal(value.replace(",", ".")) for _, _, value in candidates}) != 1:
            return None
    _, fid, base = max(candidates, key=lambda item: (item[0] or date.min, item[1]))
    delta = Decimal(target.group(1).replace(",", ".")) - Decimal(base.replace(",", "."))
    return {
        "hypothetical": True,
        "target_percent": target.group(1),
        "baseline_percent": base,
        "baseline_fact_id": fid,
        "baseline_as_of": report["as_of"],
        "delta_pp": format(delta, "f"),
        "limitation": (
            "База из цитируемой новости сводки; "
            "изменение платежа не вычислено, новая проверка текущей ставки не выполнена."
        ),
    }


def number_literals(text):
    return {Decimal(value.replace(",", ".")) for value in re.findall(r"\d+(?:[.,]\d+)?", text)}


def explicit_decision_date(statement):
    months = (
        "января",
        "февраля",
        "марта",
        "апреля",
        "мая",
        "июня",
        "июля",
        "августа",
        "сентября",
        "октября",
        "ноября",
        "декабря",
    )
    matches = re.findall(r"\b(\d{1,2})\s+(" + "|".join(months) + r")\s+(\d{4})\b", statement, re.I)
    dates = set((day, month.lower(), year) for day, month, year in matches)
    if len(dates) != 1:
        return None
    day, month, year = dates.pop()
    try:
        return date(int(year), months.index(month) + 1, int(day))
    except ValueError:
        return None

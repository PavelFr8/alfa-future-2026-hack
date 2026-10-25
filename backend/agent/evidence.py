"""Детерминированная часть проверки: существование и происхождение доказательств."""

import re
from datetime import date

from agent.llm import AgentError


def bind_source_quote(quote, source):
    """Bind a contiguous quotation to original source spelling, never fuzzy-match."""
    tokens = quote.split()
    if not tokens:
        return None
    pattern = re.compile(r"\s+".join(re.escape(token) for token in tokens), re.IGNORECASE)
    for key in ("title", "text"):
        match = pattern.search(source.get(key) or "")
        if match:
            return match.group()
    return None


def validate_recommendation_evidence(
    *, company, facts, findings, recommendations, sources, as_of=None
):
    as_of = as_of or date.today()
    by_source = {source["source_id"]: source for source in sources}
    if len(by_source) != len(sources):
        raise AgentError("Повтор идентификатора источника")
    fact_ids = {fact["id"] for fact in facts}
    finding_ids = {finding["id"] for finding in findings}
    catalog = company.get("company_evidence", {})
    for fact in facts:
        for item in fact["evidence"]:
            source = by_source.get(item["source_id"])
            if source is None:
                raise AgentError("Неизвестный источник доказательства")
            for key in ("published_at", "available_at"):
                if source.get(key) and date.fromisoformat(source[key][:10]) > as_of:
                    raise AgentError("Доказательство появилось после даты анализа")
            quote = " ".join(item["quote"].split())
            if not quote or not any(
                quote in " ".join((source.get(key) or "").split()) for key in ("title", "text")
            ):
                raise AgentError("Цитата отсутствует в источнике")
    for finding in findings:
        if not set(finding["fact_ids"]) <= fact_ids:
            raise AgentError("Вывод ссылается на неизвестный факт")
        if "company_evidence" in company:
            for key in finding["company_fields"]:
                if key not in catalog or catalog[key].get("value") is None:
                    raise AgentError("Нет проверенного значения признака компании")
            finding["company_evidence"] = {key: catalog[key] for key in finding["company_fields"]}
        else:
            finding["company_evidence"] = {}
        finding["interpretation_origin"] = "model"
    for recommendation in recommendations:
        if not set(recommendation["finding_ids"]) <= finding_ids:
            raise AgentError("Рекомендация ссылается на неизвестный вывод")
    return {
        "facts": len(facts),
        "findings": len(findings),
        "recommendations": len(recommendations),
        "references_valid": True,
    }

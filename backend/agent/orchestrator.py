"""Bounded LangGraph workflow with independently validated role outputs.

The graph owns routing and its single review retry. Nodes only update run-local
state; no checkpoint stores company data or model credentials externally.
"""

import hashlib
import json
import time
import uuid
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol, TypedDict

from jsonschema import Draft202012Validator
from langgraph.graph import END, START, StateGraph

from agent.evidence import validate_recommendation_evidence
from agent.llm import AgentError, Completion, CompletionError
from agent.reporting import claims_catalog, publish
from agent.schemas.outputs import (
    NARRATIVE_SECTIONS,
    Analysis,
    EditorialReview,
    Narrative,
    Plan,
    Recommendations,
    ReportParagraph,
    Research,
    Review,
    contract_schema,
)
from agent.tools.company_news import CompanyNewsTools, CompanyUnavailable

PROMPTS = Path(__file__).parent / "prompts"


class IncompleteAnalysis(AgentError):
    """Recoverable model/budget failure carrying only sanitized trace metadata."""

    def __init__(self, message, trace, model_data=None):
        super().__init__(message)
        self.trace = list(trace)
        self.model_data = model_data


class LLM(Protocol):
    model: str

    def complete(self, system: str, payload: dict) -> Completion: ...


class RunState(TypedDict, total=False):
    """Data exchanged by graph nodes; each invocation starts with fresh state."""

    company_id: str
    run_id: str
    as_of: str
    limit: int
    company: dict
    payload: dict
    plan: dict
    sources: list[dict]
    facts: list[dict]
    findings: list[dict]
    recommendations: list[dict]
    review: dict
    limitations: list[str]
    trace: list[dict]
    attempt: int
    retry: bool
    report: dict
    narrative: dict
    editorial_review: dict
    analysis_approved: bool


def _ids(items: list[dict]) -> set[str]:
    result = {item["id"] for item in items}
    if len(result) != len(items):
        raise AgentError("Агент вернул повторяющиеся идентификаторы.")
    return result


def _references(values: list[str], allowed: set[str]) -> None:
    if len(set(values)) != len(values) or not set(values) <= allowed:
        raise AgentError("Агент сослался на неизвестные или повторяющиеся идентификаторы.")


def model_company(company: dict) -> dict:
    """Send evidence values once and bound sector metadata; retain the full report."""
    if "company_evidence" not in company:
        return dict(company)
    result = {
        key: value
        for key, value in company.items()
        if key not in {"payment_stats", "group_stats", "sector_exposure", "counterparties"}
    }
    result["company_evidence"] = {
        key: {"value": evidence["value"]} for key, evidence in company["company_evidence"].items()
    }
    exposures = company.get("sector_exposure", [])
    result["sector_exposure"] = [
        {key: row[key] for key in ("direction", "okved2", "share")}
        for side in ("in", "out")
        for row in sorted(
            (x for x in exposures if x["direction"] == side),
            key=lambda x: float(x["share"]),
            reverse=True,
        )[:3]
    ]
    result["sector_exposure_truncated"] = len(exposures) > len(result["sector_exposure"])
    return result


def validation_paths(errors, prefix=""):
    """Describe nested validation errors without model content or credentials."""
    if isinstance(errors, dict):
        return [
            path
            for key, value in errors.items()
            for path in validation_paths(value, f"{prefix}.{key}".strip("."))
        ]
    if isinstance(errors, list):
        return [
            path
            for index, value in enumerate(errors)
            for path in validation_paths(value, f"{prefix}[{index}]")
        ]
    return [f"{prefix}:{getattr(errors, 'code', 'invalid')}"]


class Orchestrator:
    """Compile the role graph once and enforce per-run request/token budgets."""

    def __init__(
        self,
        llm: LLM,
        tools: CompanyNewsTools,
        *,
        max_total_tokens: int | None = 60000,
        max_schema_repairs: int = 0,
        partial_on_model_error: bool = False,
        publish_report: bool = False,
    ):
        self.llm = llm
        self.tools = tools
        self.max_total_tokens = max_total_tokens
        self.max_schema_repairs = max_schema_repairs
        self.partial_on_model_error = partial_on_model_error
        self.publish_report = publish_report
        graph = StateGraph(RunState)
        for name in (
            "planner",
            "collect",
            "researcher",
            "analyst",
            "advisor",
            "reviewer",
            "report_writer",
            "report_checker",
            "finish",
        ):
            graph.add_node(name, getattr(self, "_" + name))
        final_node = "report_writer" if publish_report else "finish"
        graph.add_edge(START, "planner")
        graph.add_edge("planner", "collect")
        graph.add_conditional_edges(
            "collect",
            lambda state: "researcher" if state["sources"] else final_node,
            ["researcher", final_node],
        )
        graph.add_conditional_edges(
            "researcher",
            lambda state: "analyst" if state["facts"] else final_node,
            ["analyst", final_node],
        )
        graph.add_conditional_edges(
            "analyst",
            lambda state: "advisor" if state["findings"] else final_node,
            ["advisor", final_node],
        )
        graph.add_edge("advisor", "reviewer")
        graph.add_conditional_edges(
            "reviewer",
            lambda state: "researcher" if state["retry"] else final_node,
            ["researcher", final_node],
        )
        graph.add_edge("report_writer", "report_checker")
        graph.add_edge("report_checker", "finish")
        graph.add_edge("finish", END)
        self.graph = graph.compile()

    def _step(self, role, schema, payload, trace):
        """Validate every response; allow only the configured global schema repair."""
        output_schema = contract_schema(schema())
        if role == "researcher":
            evidence = output_schema["properties"]["facts"]["items"]["properties"]["evidence"]
            evidence["items"]["properties"]["source_id"]["enum"] = [
                source["source_id"] for source in payload.get("sources", [])
            ]
        if role == "analyst":
            fields = output_schema["properties"]["findings"]["items"]["properties"]
            fields["fact_ids"]["items"]["enum"] = [item["id"] for item in payload.get("facts", [])]
            company = payload.get("company", {})
            fields["company_fields"]["items"]["enum"] = sorted(
                company.get(
                    "company_evidence",
                    {
                        key: value
                        for key, value in company.items()
                        if key != "id" and value is not None and value not in ("", [], ())
                    },
                )
            )
        if role == "advisor":
            fields = output_schema["properties"]["recommendations"]["items"]["properties"]
            fields["finding_ids"]["items"]["enum"] = [
                item["id"] for item in payload.get("findings", [])
            ]
        if role == "reviewer":
            for key, values in (
                ("approved_fact_ids", "facts"),
                ("approved_finding_ids", "findings"),
                ("approved_recommendation_ids", "recommendations"),
            ):
                output_schema["properties"][key]["items"]["enum"] = [
                    item["id"] for item in payload.get(values, [])
                ]
        if role == "report_writer":
            for field in output_schema["properties"].values():
                field["properties"]["references"]["items"]["enum"] = list(payload["claims"])
        system = (
            (PROMPTS / "common.v1.txt").read_text(encoding="utf-8")
            + "\n"
            + (PROMPTS / f"{role}.v1.txt").read_text(encoding="utf-8")
            + "\nJSON Schema (обязательный контракт):\n"
            + json.dumps(output_schema, ensure_ascii=False)
        )
        if role == "report_writer":
            payload = {**payload, "allowed_references": list(payload["claims"])}
        request_payload = payload
        while True:
            if len(trace) >= 9 + (2 if self.publish_report else 0) + self.max_schema_repairs:
                raise IncompleteAnalysis("Достигнут лимит LLM-запросов анализа.", trace)
            spent = sum(item.get("budget_tokens", 0) for item in trace)
            output_limit = getattr(self.llm, "max_tokens", 5000)
            input_bound = len(
                (system + json.dumps(request_payload, ensure_ascii=False)).encode("utf-8")
            )
            if (
                self.max_total_tokens is not None
                and spent + input_bound + output_limit > self.max_total_tokens
            ):
                raise IncompleteAnalysis(
                    "Исчерпан бюджет токенов анализа; новый запрос не отправлен.", trace
                )
            started = time.monotonic()
            try:
                reply = self.llm.complete(system, request_payload)
            except CompletionError as error:
                raise IncompleteAnalysis(f"Этап {role}: {error}", trace) from None
            except AgentError as error:
                raise AgentError(f"Этап {role}: {error}") from None
            form = schema(data=reply.data)
            valid = form.is_valid()
            schema_errors = []
            if valid:
                schema_errors = [
                    f"{'.'.join(map(str, error.absolute_path))}:{error.validator}"
                    for error in Draft202012Validator(output_schema).iter_errors(
                        form.validated_data
                    )
                ]
                valid = not schema_errors
            entry = {
                "role": role,
                "model": self.llm.model,
                "prompt_version": "v1",
                "prompt_sha256": hashlib.sha256(system.encode()).hexdigest(),
                "duration_ms": round((time.monotonic() - started) * 1000),
                "usage": reply.usage,
                "budget_tokens": reply.usage.get("total_tokens") or input_bound + output_limit,
                "normalized_fields": ["focus"]
                if valid
                and role == "planner"
                and reply.data.get("focus") != form.validated_data.get("focus")
                else [],
            }
            repairs_used = sum(bool(item.get("validation_errors")) for item in trace)
            trace.append(entry)
            if valid:
                return dict(form.validated_data)
            errors = (schema_errors or validation_paths(form.errors))[:20]
            entry["validation_errors"] = errors
            if repairs_used >= self.max_schema_repairs:
                raise IncompleteAnalysis(
                    f"Этап {role}: ответ не соответствует контракту; поля: {', '.join(errors)}.",
                    trace,
                    model_data=reply.data if role == "report_writer" else None,
                )
            request_payload = {
                **payload,
                "validation_errors": errors,
                "invalid_response": reply.data,
                "repair_instruction": "Верни исправленный JSON строго по JSON Schema.",
            }

    def run(self, company_id: str, *, limit: int = 10) -> dict:
        """Run bounded analysis and optional publication, returning the complete report."""
        if not 1 <= limit <= 20:
            raise AgentError("Число статей должно быть от 1 до 20.")
        try:
            company = deepcopy(self.tools.company(company_id))
        except CompanyUnavailable as error:
            company = {
                "id": company_id,
                "company_evidence": {},
                "data_quality": {"profile_unavailable": True},
                "limitations": [str(error)],
            }
        initial = {
            "company_id": company_id,
            "run_id": uuid.uuid4().hex,
            "as_of": datetime.now(UTC).isoformat(),
            "company": company,
            "limit": limit,
            "trace": [],
            "attempt": 0,
            "facts": [],
            "findings": [],
            "recommendations": [],
        }
        latest = initial
        try:
            for update in self.graph.stream(
                initial, stream_mode="values", config={"recursion_limit": 20, "callbacks": []}
            ):
                latest = update
            return latest["report"]
        except IncompleteAnalysis as error:
            if not self.partial_on_model_error or "company" not in latest:
                raise
            # Editorial failure must not discard previously approved business conclusions.
            if latest.get("analysis_approved"):
                latest = {
                    **latest,
                    "trace": error.trace,
                    "limitations": latest.get("limitations", []) + [str(error)],
                    "narrative": {},
                    "editorial_review": {},
                }
                return self._finish(latest)["report"]
            # Never publish an unfinished or unreviewed interpretation as approved.
            latest = {
                **latest,
                "facts": [],
                "findings": [],
                "recommendations": [],
                "sources": latest.get("sources", []),
                "plan": latest.get("plan", {}),
                "trace": error.trace,
                "limitations": latest.get("limitations", []) + [str(error)],
            }
            return self._finish(latest)["report"]

    def _planner(self, state):
        company = state["company"]
        trace = list(state["trace"])
        if company.get("data_quality", {}).get("profile_unavailable"):
            return {
                "company": company,
                "trace": trace,
                "plan": {
                    "focus": "Уточнить идентификацию компании и доступность данных.",
                    "keywords": [],
                },
            }
        plan = self._step("planner", Plan, {"company": model_company(company)}, trace)
        return {"company": company, "plan": plan, "trace": trace}

    def _collect(self, state):
        if state["company"].get("data_quality", {}).get("profile_unavailable"):
            return {"sources": [], "limitations": state["company"]["limitations"], "payload": {}}
        context = self.tools.collect(state["company"], state["limit"], state["plan"]["keywords"])
        return {
            "sources": deepcopy(context.sources),
            "limitations": list(context.limitations),
            "payload": {
                "company": model_company(state["company"]),
                "sources": context.sources,
                "plan": state["plan"],
            },
        }

    def _researcher(self, state):
        trace = list(state["trace"])
        # The researcher receives news only: company facts belong to the analyst.
        payload = {"sources": state["sources"], "plan": state["plan"]}
        for key in ("review", "previous_draft"):
            if key in state["payload"]:
                payload[key] = state["payload"][key]
        facts = self._step("researcher", Research, payload, trace)["facts"]
        self._check_evidence(facts, state["sources"])
        _ids(facts)
        return {"facts": facts, "trace": trace, "payload": {**state["payload"], "facts": facts}}

    def _analyst(self, state):
        trace = list(state["trace"])
        findings = self._step("analyst", Analysis, state["payload"], trace)["findings"]
        _ids(findings)
        company = state["company"]
        fields = (
            set(company["company_evidence"])
            if "company_evidence" in company
            else {
                key
                for key, value in company.items()
                if key != "id" and value is not None and value not in ("", [], ())
            }
        )
        for item in findings:
            _references(item["fact_ids"], _ids(state["facts"]))
            _references(item["company_fields"], fields)
        return {
            "findings": findings,
            "trace": trace,
            "payload": {**state["payload"], "findings": findings},
        }

    def _advisor(self, state):
        trace = list(state["trace"])
        items = self._step("advisor", Recommendations, state["payload"], trace)["recommendations"]
        _ids(items)
        for item in items:
            _references(item["finding_ids"], _ids(state["findings"]))
        return {
            "recommendations": items,
            "trace": trace,
            "payload": {**state["payload"], "recommendations": items},
        }

    def _reviewer(self, state):
        trace = list(state["trace"])
        review = self._step("reviewer", Review, state["payload"], trace)
        rejected = False
        for key, items in (
            ("approved_fact_ids", state["facts"]),
            ("approved_finding_ids", state["findings"]),
            ("approved_recommendation_ids", state["recommendations"]),
        ):
            allowed = _ids(items)
            _references(review[key], allowed)
            rejected |= set(review[key]) != allowed
        retry = state["attempt"] == 0 and (rejected or bool(review["issues"]))
        if retry:
            return {
                "retry": True,
                "attempt": 1,
                "trace": trace,
                "payload": {
                    "company": model_company(state["company"]),
                    "sources": state["sources"],
                    "plan": state["plan"],
                    "review": review,
                    "previous_draft": {
                        key: state[key] for key in ("facts", "findings", "recommendations")
                    },
                },
            }
        facts = [x for x in state["facts"] if x["id"] in review["approved_fact_ids"]]
        findings = [
            x
            for x in state["findings"]
            if x["id"] in review["approved_finding_ids"] and set(x["fact_ids"]) <= _ids(facts)
        ]
        items = [
            x
            for x in state["recommendations"]
            if x["id"] in review["approved_recommendation_ids"]
            and set(x["finding_ids"]) <= _ids(findings)
        ]
        validate_recommendation_evidence(
            company=state["company"],
            facts=facts,
            findings=findings,
            recommendations=items,
            sources=state["sources"],
        )
        sources = {x["source_id"]: x for x in state["sources"]}
        for fact in facts:
            fact["source_types"] = sorted(
                {
                    sources[e["source_id"]].get("source_type", "external_news")
                    for e in fact["evidence"]
                }
            )
        limitations = state["limitations"] + review["issues"]
        if rejected:
            limitations.append("Часть выводов отклонена при проверке.")
        return {
            "retry": False,
            "analysis_approved": True,
            "trace": trace,
            "facts": facts,
            "findings": findings,
            "recommendations": items,
            "limitations": limitations,
        }

    def _publication_step(self, role, schema, payload, trace):
        """A publishing transport failure cannot destroy approved analysis."""
        try:
            return self._step(role, schema, payload, trace)
        except IncompleteAnalysis as error:
            if role == "report_writer" and isinstance(error.model_data, dict):
                partial = {}
                for key in NARRATIVE_SECTIONS:
                    form = ReportParagraph(data=error.model_data.get(key))
                    if form.is_valid() and set(form.validated_data["references"]) <= set(
                        payload["claims"]
                    ):
                        partial[key] = dict(form.validated_data)
                if partial:
                    trace[:] = error.trace
                    return partial
            raise
        except AgentError as error:
            raise IncompleteAnalysis(str(error), trace) from None

    def _report_writer(self, state):
        """Compose business prose only after collecting approved material."""
        trace = list(state["trace"])
        base = self._analysis_report(state)
        narrative = self._publication_step(
            "report_writer",
            Narrative,
            {
                "claims": claims_catalog(base),
                "limitations": base["limitations"],
            },
            trace,
        )
        return {"narrative": narrative, "trace": trace, "analysis_approved": True}

    def _report_checker(self, state):
        """Review the prose separately from the earlier news/causal review."""
        trace = list(state["trace"])
        review = self._publication_step(
            "report_checker",
            EditorialReview,
            {
                "claims": claims_catalog(self._analysis_report(state)),
                "narrative": state["narrative"],
            },
            trace,
        )
        _references(review["approved_sections"], set(NARRATIVE_SECTIONS))
        return {"editorial_review": review, "trace": trace}

    def _finish(self, state):
        report = self._analysis_report(state)
        return {"report": publish(report, state.get("narrative"), state.get("editorial_review"))}

    def _analysis_report(self, state):
        limitations = list(state["limitations"])
        if not state["findings"]:
            limitations.append("Недостаточно подтверждённых данных для персональных выводов.")
        return {
            "schema_version": "3.0",
            "run_id": state.get("run_id") or uuid.uuid4().hex,
            "company_id": state["company_id"],
            "as_of": state.get("as_of") or datetime.now(UTC).isoformat(),
            "status": "partial" if limitations else "completed",
            **{
                key: state[key]
                for key in (
                    "company",
                    "plan",
                    "facts",
                    "findings",
                    "recommendations",
                    "sources",
                    "trace",
                )
            },
            "limitations": list(dict.fromkeys(limitations)),
        }

    @staticmethod
    def _check_evidence(facts, sources):
        by_id = {s["source_id"]: s for s in sources}
        for fact in facts:
            for evidence in fact["evidence"]:
                source = by_id.get(evidence["source_id"])
                quote = " ".join(evidence["quote"].split())
                if source is None or not any(
                    quote in " ".join(source.get(key, "").split()) for key in ("title", "text")
                ):
                    raise AgentError(
                        "Исследователь вернул неизвестный источник или неточную цитату."
                    )

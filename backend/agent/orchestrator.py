"""Bounded LangGraph workflow with independently validated role outputs.

Each rejected event gets one semantic repair. A second rejection is terminal.
Nodes update run-local state; company data is not shared through checkpoints.
"""

import hashlib
import json
import re
import time
import uuid
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol, TypedDict

from jsonschema import Draft202012Validator
from langgraph.graph import END, START, StateGraph

from agent.bank_search.service import sources_for_cards
from agent.completion import analysis_completion
from agent.evidence import bind_source_quote, validate_recommendation_evidence
from agent.expert_workflow import ExpertWorkflow, card_hash, compact_card, review_card
from agent.failures import record_stage_failure
from agent.grounding import (
    CHECK_DIMENSIONS,
    observation_catalog,
    resolve_finding,
    uncovered_news_facts,
    validate_grounded_finding,
)
from agent.llm import (
    AgentError,
    Completion,
    CompletionError,
    GatewayUnavailable,
    InvalidJSONCompletion,
)
from agent.metrics import payment_diagnostics
from agent.quality import unsupported_quantities
from agent.reporting import claims_catalog, publish
from agent.schemas.outputs import (
    NARRATIVE_SECTIONS,
    Analysis,
    EditorialReview,
    GroundedAnalysis,
    GroundedReview,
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
    bank_sources: list[dict]
    bank_search: dict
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
    drafts: list[dict]
    grounding_errors: list[str]
    expert_cards: list[dict]
    strategy_cards: list[dict]
    excluded_events: list[dict]
    expert_card_hashes: dict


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
        key: {
            "value": evidence["value"],
            **({"unit": evidence["unit"]} if evidence.get("unit") else {}),
            **(
                {"meaning": "МЕЖДУ РАЗНЫМИ группами, внешние для данной группы переводы"}
                if key.endswith("between_known_groups_amount")
                else {}
            ),
            **(
                {"meaning": "ВНУТРИ одной известной группы"}
                if key.endswith("intragroup_amount")
                else {}
            ),
            **(
                {"meaning": "Группа контрагента неизвестна; не тождественно отсутствию профиля"}
                if key.endswith("unclassified_group_amount")
                else {}
            ),
        }
        for key, evidence in company["company_evidence"].items()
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


class Orchestrator(ExpertWorkflow):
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
        review_llm: LLM | None = None,
        grounded: bool = False,
        expert_pipeline: bool = False,
        strategy_llm: LLM | None = None,
    ):
        self.llm = llm
        self.review_llm = review_llm or llm
        self.strategy_llm = strategy_llm or llm
        self.tools = tools
        self.max_total_tokens = max_total_tokens
        self.max_schema_repairs = max_schema_repairs
        self.partial_on_model_error = partial_on_model_error
        self.expert_pipeline = expert_pipeline
        self.grounded = grounded or expert_pipeline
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
            "strategist",
        ):
            graph.add_node(name, getattr(self, "_" + name))
        final_node = "report_writer" if self.publish_report and not expert_pipeline else "finish"
        reviewed_node = "strategist" if expert_pipeline else final_node
        graph.add_edge(START, "planner")
        graph.add_edge("planner", "collect")
        graph.add_conditional_edges(
            "collect",
            lambda state: (
                "researcher"
                if state["sources"]
                else ("analyst" if self._has_structural_data(state["company"]) else final_node)
            ),
            ["researcher", "analyst", final_node],
        )
        graph.add_conditional_edges(
            "researcher",
            lambda state: (
                "analyst"
                if state["facts"] or self._has_structural_data(state["company"])
                else final_node
            ),
            ["analyst", final_node],
        )
        graph.add_conditional_edges(
            "analyst",
            lambda state: (
                ("reviewer" if state.get("drafts") or state["facts"] else final_node)
                if self.grounded
                else (
                    "advisor" if state["findings"] else "reviewer" if state["facts"] else final_node
                )
            ),
            ["advisor", "reviewer", final_node],
        )
        graph.add_edge("advisor", "reviewer")
        graph.add_conditional_edges(
            "reviewer",
            lambda state: (
                ("researcher" if state["sources"] and not self.grounded else "analyst")
                if state["retry"]
                else reviewed_node
            ),
            list(dict.fromkeys(["researcher", "analyst", reviewed_node])),
        )
        graph.add_edge("strategist", "finish")
        graph.add_edge("report_writer", "report_checker")
        graph.add_edge("report_checker", "finish")
        graph.add_edge("finish", END)
        self.graph = graph.compile()

    def _step(self, role, schema, payload, trace):
        """Expose each call as a separate lifecycle, including bounded repairs."""
        operation_id = f"agent-{uuid.uuid4().hex[:12]}"
        callback = getattr(self, "stage_callback", None)
        card_ids = (
            [payload["event_id"]]
            if payload.get("event_id")
            else [card["id"] for card in payload.get("findings", [])]
        )
        start = len(trace)
        metadata = {"id": operation_id, "role": role, "card_ids": card_ids}
        if callback:
            callback({**metadata, "status": "running"})
        try:
            result = self._perform_step(role, schema, payload, trace)
        except IncompleteAnalysis as error:
            if len(trace) == start:
                trace.append({"role": role, "duration_ms": 0, "budget_tokens": 0})
            trace[-1].setdefault("error", "stage_incomplete")
            error.trace = list(trace)
            if callback:
                callback({**metadata, "status": "warning"})
            raise
        except Exception as error:
            if callback:
                callback({**metadata, "status": "warning"})
            if not isinstance(error, AgentError):
                detail = record_stage_failure(trace, role, error, card_ids)
                raise IncompleteAnalysis(detail, list(trace)) from None
            raise
        else:
            if callback:
                checks = result.get("assessments", [])
                rejected = [
                    row["id"]
                    for row in checks
                    if not all(row[key]["supported"] for key in CHECK_DIMENSIONS)
                ]
                callback({**metadata, "status": "done", "rejected_ids": rejected})
            return result
        finally:
            for entry in trace[start:]:
                entry.update(operation_id=operation_id, card_ids=card_ids)

    def _perform_step(self, role, schema, payload, trace):
        """Validate responses; expert cards get a bounded local repair, legacy runs a global one."""
        callback = getattr(self, "progress_callback", None)
        if callback:
            callback(role)
        llm = (
            self.strategy_llm
            if role == "strategist"
            else self.review_llm
            if role in {"reviewer", "reasoned_reviewer", "strategy_reviewer", "followup_reviewer"}
            else self.llm
        )
        output_schema = contract_schema(schema())
        if role in {"reasoner", "news_expert", "strategist"}:
            fields = (
                output_schema["properties"]
                if role == "news_expert"
                else output_schema["properties"]["findings"]["items"]["properties"]
            )
            if getattr(self, "require_client_takeaway", False):
                card_schema = (
                    output_schema
                    if role == "news_expert"
                    else output_schema["properties"]["findings"]["items"]
                )
                card_schema["required"].append("client_takeaway")
            fields["observations"]["items"]["enum"] = list(payload["observations"])
            fields["fact_ids"]["items"]["enum"] = [item["id"] for item in payload["facts"]]
            fields["company_fields"]["items"]["enum"] = list(payload["company"]["company_evidence"])
            if role == "reasoner" and self.expert_pipeline:
                fields["id"]["enum"] = ["I1", "I2"]
                fields["scope"]["enum"] = ["company"]
                output_schema["properties"]["findings"]["maxItems"] = 2
            if role == "news_expert":
                fields["id"]["enum"] = [payload["event_id"]]
                fields["scope"]["enum"] = ["event"]
            fields["bank_evidence"]["items"]["properties"]["source_id"]["enum"] = [
                source["source_id"] for source in payload.get("bank_sources", [])
            ]
            if role == "strategist":
                fields["expert_ids"]["items"]["enum"] = [
                    item["id"] for item in payload["expert_cards"]
                ]
                fields["id"]["enum"] = payload.get("candidate_ids", ["I101", "I102", "I103"])
                output_schema["properties"]["findings"]["maxItems"] = min(
                    3, len(fields["id"]["enum"])
                )
        if role in {"reasoned_reviewer", "strategy_reviewer"}:
            output_schema["properties"]["assessments"]["items"]["properties"]["id"]["enum"] = [
                item["id"] for item in payload["findings"]
            ]
            output_schema["properties"]["approved_fact_ids"]["items"]["enum"] = [
                item["id"] for item in payload["facts"]
            ]
        if role == "researcher":
            evidence = output_schema["properties"]["facts"]["items"]["properties"]["evidence"]
            evidence["items"]["properties"]["source_id"]["enum"] = [
                source["source_id"] for source in payload.get("sources", [])
            ]
        if role == "followup":
            output_schema["properties"]["fact_ids"]["items"]["enum"] = [
                item["id"] for item in payload.get("facts", [])
            ]
            output_schema["properties"]["company_fields"]["items"]["enum"] = list(
                payload["company"]["company_evidence"]
            )
            output_schema["properties"]["bank_evidence"]["items"]["properties"]["source_id"][
                "enum"
            ] = [item["source_id"] for item in payload.get("bank_sources", [])]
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
        json_retries = 0
        step_trace_start = len(trace)
        while True:
            call_limit = (
                96
                if self.expert_pipeline
                else (5 if self.grounded else 9) + (2 if self.publish_report else 0)
            )
            if len(trace) >= call_limit + self.max_schema_repairs:
                raise IncompleteAnalysis("Достигнут лимит LLM-запросов анализа.", trace)
            spent = sum(item.get("budget_tokens", 0) for item in trace)
            output_limit = getattr(llm, "max_tokens", 5000)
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
            entry = {
                "role": role,
                "model": llm.model,
                "reasoning_effort": getattr(llm, "reasoning_effort", None),
                "prompt_version": "v1",
                "prompt_sha256": hashlib.sha256(system.encode()).hexdigest(),
                **(
                    {"company_context_sha256": card_hash(payload["company"])}
                    if "company" in payload
                    else {}
                ),
            }
            started = time.monotonic()
            try:
                reply = llm.complete(system, request_payload)
            except (CompletionError, GatewayUnavailable) as error:
                entry.update(
                    {
                        "duration_ms": round((time.monotonic() - started) * 1000),
                        "usage": {},
                        "usage_unknown": True,
                        "budget_tokens": input_bound + output_limit,
                        "error": "gateway_unavailable"
                        if isinstance(error, GatewayUnavailable)
                        else "incomplete_completion",
                    }
                )
                trace.append(entry)
                if (
                    isinstance(error, InvalidJSONCompletion)
                    and json_retries < self.max_schema_repairs
                ):
                    json_retries += 1
                    entry["response_retry"] = "invalid_json"
                    request_payload = {
                        **payload,
                        "repair_instruction": (
                            "Предыдущий ответ не является корректным JSON-объектом. "
                            "Повтори ответ строго по JSON Schema, "
                            "без Markdown и пояснений вне JSON."
                        ),
                    }
                    continue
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
                for collection in ("facts", "findings", "recommendations", "assessments"):
                    items = form.validated_data.get(collection, [])
                    ids = [item["id"] for item in items]
                    if len(ids) != len(set(ids)):
                        schema_errors.append(f"{collection}:duplicate_ids")
                valid = not schema_errors
            entry.update(
                {
                    "duration_ms": round((time.monotonic() - started) * 1000),
                    "usage": reply.usage,
                    "budget_tokens": reply.usage.get("total_tokens") or input_bound + output_limit,
                    "normalized_fields": ["focus"]
                    if valid
                    and role == "planner"
                    and reply.data.get("focus") != form.validated_data.get("focus")
                    else [],
                }
            )
            repairs_used = sum(
                bool(item.get("validation_errors"))
                for item in (trace[step_trace_start:] if self.expert_pipeline else trace)
            )
            trace.append(entry)
            if valid:
                return dict(form.validated_data)
            discard = getattr(llm, "discard", None)
            if discard:
                discard(system, request_payload)
            errors = (schema_errors or validation_paths(form.errors))[:20]
            entry["validation_errors"] = errors
            if repairs_used >= self.max_schema_repairs:
                # An invalid sibling must not erase valid candidates. Kept items
                # still pass the ordinary evidence checks and independent review.
                collection = {
                    "analyst": "findings",
                    "advisor": "recommendations",
                    "strategist": "findings",
                }.get(role)
                if collection and isinstance(reply.data.get(collection), list):
                    kept, discarded = [], []
                    for index, item in enumerate(reply.data[collection]):
                        candidate = schema(data={collection: [item]})
                        if candidate.is_valid() and Draft202012Validator(output_schema).is_valid(
                            candidate.validated_data
                        ):
                            kept.append(candidate.validated_data[collection][0])
                        else:
                            discarded.append(index)
                    combined = schema(data={collection: kept})
                    if (
                        kept
                        and combined.is_valid()
                        and Draft202012Validator(output_schema).is_valid(combined.validated_data)
                    ):
                        entry["discarded_item_indices"] = discarded
                        return dict(combined.validated_data)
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
        except Exception as error:
            if not isinstance(error, IncompleteAnalysis):
                if isinstance(error, AgentError) or not self.partial_on_model_error:
                    raise
                trace = list(latest.get("trace", []))
                detail = record_stage_failure(trace, "workflow", error)
                error = IncompleteAnalysis(detail, trace)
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
            # A failed retry must retain the immutable subset approved in the first review.
            if self.expert_pipeline and latest.get("review"):
                verdict = latest["review"]
                allowed_facts = set(verdict.get("approved_fact_ids", []))
                allowed_cards = set(verdict.get("approved_finding_ids", []))
                facts = [item for item in latest["facts"] if item["id"] in allowed_facts]
                findings = [
                    item
                    for item in latest["findings"]
                    if item["id"] in allowed_cards and set(item["fact_ids"]) <= allowed_facts
                ]
                allowed_cards = {item["id"] for item in findings}
                actions = [
                    item
                    for item in latest["recommendations"]
                    if set(item["finding_ids"]) <= allowed_cards
                ]
                validate_recommendation_evidence(
                    company=latest["company"],
                    facts=facts,
                    findings=findings,
                    recommendations=actions,
                    sources=latest["sources"],
                    as_of=datetime.fromisoformat(latest["as_of"]).date(),
                )
                return self._finish(
                    {
                        **latest,
                        "facts": facts,
                        "findings": findings,
                        "recommendations": actions,
                        "trace": error.trace,
                        "limitations": latest.get("limitations", []) + [str(error)],
                    }
                )["report"]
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
        if self.grounded:
            return {
                "plan": {
                    "focus": "Проверяемые выводы по профилю и доступным новостям.",
                    "keywords": [],
                }
            }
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
        callback = getattr(self, "stage_callback", None)
        metadata = {"id": f"bank-{uuid.uuid4().hex[:12]}", "role": "bank_search"}
        if callback:
            callback({**metadata, "status": "running"})
        try:
            context = self.tools.collect(
                state["company"], state["limit"], state["plan"]["keywords"]
            )
        except Exception:
            if callback:
                callback({**metadata, "status": "warning"})
            raise
        if callback:
            callback(
                {
                    **metadata,
                    "status": "warning"
                    if context.bank_search.get("status") == "unavailable"
                    else "done",
                }
            )
        return {
            "sources": deepcopy(context.sources),
            "bank_sources": deepcopy(context.bank_sources),
            "bank_search": deepcopy(context.bank_search),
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
        payload = {
            "sources": state["sources"],
            "plan": state["plan"],
            "relevance_context": {
                key: state["company"].get(key)
                for key in ("okved_name", "region", "has_foreign_trade", "trade_countries")
            },
        }
        for key in ("review", "previous_draft"):
            if key in state["payload"]:
                payload[key] = state["payload"][key]
        limitations = list(state["limitations"])
        try:
            facts = self._step("researcher", Research, payload, trace)["facts"]
        except IncompleteAnalysis as error:
            if not self.partial_on_model_error or not self._has_structural_data(state["company"]):
                raise
            trace = error.trace
            facts = []
            limitations.append(str(error))
        _ids(facts)
        supported = []
        sources = {item["source_id"]: item for item in state["sources"]}
        bindings = []
        for fact in facts:
            for evidence in fact["evidence"]:
                original = bind_source_quote(
                    evidence["quote"], sources.get(evidence["source_id"], {})
                )
                if original is not None and original != evidence["quote"]:
                    bindings.append({"fact_id": fact["id"], "source_id": evidence["source_id"]})
                    evidence["quote"] = original
            try:
                self._check_evidence([fact], state["sources"])
            except AgentError:
                if not self.partial_on_model_error:
                    raise
                limitations.append(
                    f"Факт {fact['id']} исключён: цитата не совпадает с переданным источником."
                )
            else:
                supported.append(fact)
        if bindings and trace:
            trace[-1]["source_quote_bindings"] = bindings
        return {
            "facts": supported,
            "findings": [],
            "recommendations": [],
            "trace": trace,
            "limitations": limitations,
            "payload": {**state["payload"], "facts": supported},
        }

    def _analyst(self, state):
        if self.grounded:
            return self._grounded_analyst(state)
        trace = list(state["trace"])
        payload = {
            **state["payload"],
            "facts": state.get("facts", []),
            "payment_diagnostics": payment_diagnostics(state["company"]),
        }
        findings = self._dedupe_findings(
            self._step(
                "analyst",
                Analysis,
                {key: value for key, value in payload.items() if key != "sources"},
                trace,
            )["findings"]
        )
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
            "recommendations": [],
            "trace": trace,
            "payload": {**payload, "findings": findings, "recommendations": []},
        }

    def _grounded_analyst(self, state):
        if self.expert_pipeline and state["facts"]:
            return self._expert_analyst(state)
        trace = list(state["trace"])
        catalog = observation_catalog(state["company"])
        payload = {
            "company": model_company(state["company"]),
            "observations": catalog,
            "bank_sources": state.get("bank_sources", []),
            "facts": state["facts"],
            "capabilities": state["company"].get("analysis_capabilities", {}),
        }
        if state["attempt"]:
            payload["review"] = state["payload"].get("review", {})
            payload["previous_draft"] = state.get("drafts", [])
        if not catalog and not state["facts"]:
            return {"drafts": [], "findings": [], "recommendations": [], "trace": trace}
        drafts = self._step("reasoner", GroundedAnalysis, payload, trace)["findings"]
        _ids(drafts)
        findings, recommendations, errors = [], [], []
        for draft in drafts:
            issues = validate_grounded_finding(
                draft, state["company"], catalog, state["facts"], state.get("bank_sources", [])
            )
            if issues:
                errors.extend(f"{draft['id']}: {issue}" for issue in issues)
                continue
            finding = resolve_finding(draft, catalog)
            findings.append(finding)
            recommendations.append(
                {
                    "id": "R" + draft["id"][1:],
                    "action": draft["verification"],
                    "rationale": draft["decision"],
                    "finding_ids": [draft["id"]],
                }
            )
        return {
            "trace": trace,
            "drafts": drafts,
            "grounding_errors": errors,
            "findings": findings,
            "recommendations": recommendations,
            "payload": {**payload, "findings": findings, "recommendations": recommendations},
        }

    def _grounded_review(self, state, trace):
        all_findings, facts = state["findings"], state["facts"]
        locked_ids = (
            set(state.get("review", {}).get("approved_finding_ids", []))
            if self.expert_pipeline and state["attempt"]
            else set()
        )
        locked_checks = [
            check
            for check in state.get("review", {}).get("assessments", [])
            if check["id"] in locked_ids
        ]
        findings = [item for item in all_findings if item["id"] not in locked_ids]
        batched = self.expert_pipeline and len(findings) > 3
        if (not findings and not facts) or (self.expert_pipeline and locked_ids and not findings):
            result = {"approved_fact_ids": [], "assessments": [], "issues": []}
        elif batched:
            from agent.review_batches import review_batches

            result = review_batches(self, state, findings, locked_ids, trace)
        else:
            cited_sources = {e["source_id"] for fact in facts for e in fact["evidence"]}
            result = self._step(
                "reasoned_reviewer",
                GroundedReview,
                {
                    "company": model_company(state["company"]),
                    "findings": [review_card(card) for card in findings]
                    if self.expert_pipeline
                    else findings,
                    "approved_expert_cards": [
                        compact_card(item) for item in all_findings if item["id"] in locked_ids
                    ],
                    "review_scope": "pending_cards_only" if locked_ids else "all_cards",
                    "facts": facts,
                    "sources": [
                        source
                        for source in state["sources"]
                        if source["source_id"] in cited_sources
                    ],
                    "bank_sources": sources_for_cards(state.get("bank_sources", []), findings)
                    if self.expert_pipeline
                    else state.get("bank_sources", []),
                    "capabilities": state["company"].get("analysis_capabilities", {}),
                },
                trace,
            )
            assessments = result["assessments"]
            if _ids(assessments) != _ids(findings):
                raise IncompleteAnalysis(
                    "Ревью не содержит отдельной проверки каждого вывода.", trace
                )
            trace[-1]["assessments"] = assessments
        if self.expert_pipeline and not batched:
            # A concrete error about a card cannot coexist with its approval.
            for issue in result["issues"]:
                targets = set(re.findall(r"\bI[1-9][0-9]{0,2}\b", issue))
                for check in result["assessments"]:
                    if check["id"] in targets:
                        check["evidence"] = {"supported": False, "reason": issue[:500]}
        if locked_checks:
            result["assessments"] = locked_checks + result["assessments"]
            locked_fact_ids = {
                fid for item in all_findings if item["id"] in locked_ids for fid in item["fact_ids"]
            }
            result["approved_fact_ids"] = list(
                dict.fromkeys(list(locked_fact_ids) + result["approved_fact_ids"])
            )
        approved = [
            check["id"]
            for check in result["assessments"]
            if all(check[key]["supported"] for key in CHECK_DIMENSIONS)
        ]
        for entry in trace:
            if (
                entry.get("error")
                and entry.get("card_ids")
                and set(entry["card_ids"]) <= set(approved)
            ):
                entry["recovered"] = True
        issues = list(result["issues"]) + state.get("grounding_errors", [])
        missing = uncovered_news_facts(
            facts,
            [finding for finding in all_findings if finding["id"] in approved],
            state["sources"],
        )
        if missing:
            issues.append(
                "Добавь отдельную интерпретацию пропущенных новостей: "
                + ", ".join(missing)
                + ". При отсутствии экспозиции объясни границу применимости, kind=neutral."
            )
        for check in result["assessments"]:
            issues.extend(
                f"{check['id']}/{key}: {check[key]['reason']}"
                for key in CHECK_DIMENSIONS
                if not check[key]["supported"]
            )
        return {
            **result,
            "approved_finding_ids": approved,
            "approved_recommendation_ids": [
                item["id"]
                for item in state["recommendations"]
                if set(item["finding_ids"]) <= set(approved)
            ],
            "issues": issues,
        }

    @staticmethod
    def _has_structural_data(company):
        return bool(
            company.get("payment_stats")
            or company.get("group_stats")
            or company.get("sector_exposure")
        )

    @staticmethod
    def _dedupe_findings(findings):
        """Drop repeated model conclusions by normalized text and token overlap."""
        seen = set()
        result = []
        for item in findings:
            normalized = " ".join(item["explanation"].casefold().split())
            tokens = set(re.findall(r"[\w]+", normalized))
            key = (
                normalized,
                tuple(sorted(item["company_fields"])),
                tuple(sorted(item["fact_ids"])),
            )
            duplicate = key in seen or any(
                tokens
                and set(item["company_fields"]) == set(previous["company_fields"])
                and set(item["fact_ids"]) == set(previous["fact_ids"])
                and re.findall(r"\d+(?:[.,]\d+)?", normalized)
                == re.findall(r"\d+(?:[.,]\d+)?", previous["explanation"].casefold())
                and len(tokens & previous["_tokens"]) / len(tokens | previous["_tokens"]) >= 0.78
                for previous in result
            )
            if not duplicate:
                seen.add(key)
                result.append({**item, "_tokens": tokens})
        return [{key: value for key, value in item.items() if key != "_tokens"} for item in result]

    def _advisor(self, state):
        trace = list(state["trace"])
        payload = {
            key: value
            for key, value in state["payload"].items()
            if key not in {"sources", "previous_draft"}
        }
        items = self._step("advisor", Recommendations, payload, trace)["recommendations"]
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
        review = (
            self._grounded_review(state, trace)
            if self.grounded
            else self._step("reviewer", Review, state["payload"], trace)
        )
        numeric_issues = []
        for finding in [] if self.grounded else state["findings"]:
            unsupported = unsupported_quantities(finding, state["company"], state["facts"])
            if unsupported:
                review["approved_finding_ids"] = [
                    key for key in review["approved_finding_ids"] if key != finding["id"]
                ]
                numeric_issues.append(
                    f"{finding['id']}: числовые значения не подтверждены указанными "
                    f"company_fields и расчётами: {', '.join(unsupported)}. "
                    "Исправь единицы, число или укажи все исходные поля расчёта."
                )
        for recommendation in [] if self.grounded else state["recommendations"]:
            cited = [
                finding
                for finding in state["findings"]
                if finding["id"] in recommendation["finding_ids"]
            ]
            unsupported = unsupported_quantities(
                {
                    "explanation": recommendation["action"] + " " + recommendation["rationale"],
                    "company_fields": list(
                        {key for item in cited for key in item["company_fields"]}
                    ),
                    "fact_ids": list({key for item in cited for key in item["fact_ids"]}),
                },
                state["company"],
                state["facts"],
            )
            if unsupported:
                review["approved_recommendation_ids"] = [
                    key
                    for key in review["approved_recommendation_ids"]
                    if key != recommendation["id"]
                ]
                numeric_issues.append(
                    f"{recommendation['id']}: числа в действии не подтверждены основаниями: "
                    + ", ".join(unsupported)
                )
        review["issues"].extend(numeric_issues)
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
            callback = getattr(self, "stage_callback", None)
            if callback:
                callback(
                    {
                        "id": f"revision-{uuid.uuid4().hex[:12]}",
                        "role": "revision",
                        "status": "warning",
                        "detail": "Исправляю замечания ревьюера. Одобренные выводы сохраняются.",
                    }
                )
            return {
                "retry": True,
                "attempt": state["attempt"] + 1,
                "review": review,
                "facts": [
                    item for item in state["facts"] if item["id"] in review["approved_fact_ids"]
                ]
                if self.grounded and not self.expert_pipeline
                else state["facts"],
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
            as_of=datetime.fromisoformat(state["as_of"]).date(),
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
        excluded = []
        if self.expert_pipeline and state["attempt"] == 1:
            from agent.event_outcomes import excluded_after_second_review

            excluded = excluded_after_second_review(state, findings, review, trace)
            if excluded:
                review["issues"] = [
                    issue
                    for issue in review["issues"]
                    if not issue.startswith("Добавь отдельную интерпретацию пропущенных новостей:")
                ]
                limitations = [
                    issue
                    for issue in limitations
                    if not issue.startswith("Добавь отдельную интерпретацию пропущенных новостей:")
                ]
        return {
            "retry": False,
            "analysis_approved": True,
            "review": review,
            "trace": trace,
            "facts": facts,
            "findings": findings,
            "recommendations": items,
            "limitations": limitations,
            "excluded_events": excluded,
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
        for entry in state.get("trace", []):
            discarded = entry.get("discarded_item_indices", [])
            if discarded:
                limitations.append(
                    f"Этап {entry['role']}: исключено элементов с неверным контрактом: "
                    f"{len(discarded)}. Остальные прошли обычную проверку."
                )
        if self.grounded:
            missing = uncovered_news_facts(state["facts"], state["findings"], state["sources"])
            if self.expert_pipeline:
                from agent.event_outcomes import excluded_fact_ids

                excluded = excluded_fact_ids(state)
                missing = [fid for fid in missing if fid not in excluded]
            if missing:
                limitations.append("Нет одобренной интерпретации событий: " + ", ".join(missing))
            extracted_sources = {
                evidence["source_id"] for fact in state["facts"] for evidence in fact["evidence"]
            }
            extracted_clusters = {
                source.get("cluster_id") or source["source_id"]
                for source in state["sources"]
                if source["source_id"] in extracted_sources
            }
            unextracted = [
                source["source_id"]
                for source in state["sources"]
                if (source.get("cluster_id") or source["source_id"]) not in extracted_clusters
            ]
            if unextracted:
                limitations.append(
                    "Публикации без одобренного новостного факта: " + ", ".join(unextracted)
                )
            if not state.get("bank_sources"):
                limitations.append(
                    "Аналитические материалы Альфа-Банка не подключены; "
                    "интерпретации являются выводами модели, а не позицией банка."
                )
        if not state["findings"]:
            limitations.append("Недостаточно подтверждённых данных для персональных выводов.")
        result = {
            "schema_version": "4.0" if self.grounded else "3.0",
            "pipeline": "grounded" if self.grounded else "legacy",
            "bank_sources": deepcopy(state.get("bank_sources", [])),
            "bank_search": deepcopy(state.get("bank_search", {})),
            **(
                {
                    "analysis_mode": "expert_cards",
                    "excluded_events": deepcopy(state.get("excluded_events", [])),
                    "expert_cards": deepcopy(state.get("expert_cards", state["findings"])),
                    "strategy_cards": deepcopy(state.get("strategy_cards", [])),
                    "expert_card_hashes": dict(
                        state.get(
                            "expert_card_hashes",
                            {item["id"]: card_hash(item) for item in state["findings"]},
                        )
                    ),
                }
                if self.expert_pipeline
                else {}
            ),
            "review": state.get("review", {}),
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
            "payment_diagnostics": payment_diagnostics(state["company"]),
        }
        if self.expert_pipeline:
            result.update(analysis_completion(result))
        return result

    @staticmethod
    def _check_evidence(facts, sources):
        by_id = {s["source_id"]: s for s in sources}
        for fact in facts:
            for evidence in fact["evidence"]:
                source = by_id.get(evidence["source_id"])
                quote = " ".join(evidence["quote"].split())
                if source is None or not any(
                    quote in " ".join((source.get(key) or "").split()) for key in ("title", "text")
                ):
                    raise AgentError(
                        "Исследователь вернул неизвестный источник или неточную цитату."
                    )

"""Конфигурация LLM-шлюза из инструкции организаторов."""

import os
from contextlib import contextmanager
from urllib.parse import urlsplit

import httpx

from agent.llm import AgentError, GatewayLLM
from agent.orchestrator import Orchestrator
from agent.tools.company_news import CompanyNewsTools

ALLOWED_MODELS = frozenset(
    {
        "google/gemma-4-26b-a4b-it",
        "z-ai/glm-5.3-flash",
        "qwen/qwen3.6-35b-a3b",
        "deepseek/deepseek-v4.1-flash",
        "qwen/qwen3-vl-30b-a3b-instruct",
        "moonshotai/kimi-k2.6",
    }
)


@contextmanager
def analysis_runner():
    key = os.environ.get("LLM_API_KEY", "").strip()
    model = os.environ.get("LLM_MODEL", "").strip()
    base_url = os.environ.get("LLM_BASE_URL", "").strip()
    if not key:
        raise AgentError("Задайте LLM_API_KEY в окружении.")
    if model not in ALLOWED_MODELS:
        raise AgentError("Задайте LLM_MODEL из списка разрешённых моделей кейса.")
    try:
        url = urlsplit(base_url)
        if url.scheme != "https" or not url.hostname or url.username or url.password:
            raise ValueError
        if url.query or url.fragment:
            raise ValueError
        pipeline = os.environ.get("LLM_PIPELINE", "expert").strip()
        timeout = float(os.environ.get("LLM_TIMEOUT_SECONDS", "60"))
        effort = os.environ.get("LLM_REASONING_EFFORT", "").strip()
        if not effort and model.startswith(("deepseek/", "z-ai/glm-")):
            effort = "none"
        if effort not in {"", "none", "low", "high", "max"}:
            raise ValueError
        review_effort = os.environ.get("LLM_REVIEW_REASONING_EFFORT", effort).strip()
        if review_effort not in {"", "none", "low", "high", "max"}:
            raise ValueError
        strategy_effort = os.environ.get(
            "LLM_STRATEGY_REASONING_EFFORT", "high" if pipeline == "expert" else effort
        ).strip()
        if strategy_effort not in {"", "none", "low", "high", "max"}:
            raise ValueError
        output_tokens = int(
            os.environ.get("LLM_MAX_OUTPUT_TOKENS", "8000" if pipeline == "expert" else "5000")
        )
        if pipeline not in {"expert", "grounded", "legacy"}:
            raise ValueError
        schema_repairs = int(os.environ.get("LLM_SCHEMA_REPAIRS", "1"))
        if schema_repairs not in (0, 1):
            raise ValueError
        total_tokens = int(
            os.environ.get("LLM_MAX_TOTAL_TOKENS", "200000" if pipeline == "expert" else "60000")
        )
        if not 256 <= output_tokens <= 16000 or not (
            total_tokens == 0 or 5000 <= total_tokens <= 200000
        ):
            raise ValueError
        if not 1 <= timeout <= 180:
            raise ValueError
    except ValueError:
        raise AgentError(
            "Проверьте LLM_BASE_URL, LLM_TIMEOUT_SECONDS и лимиты LLM-токенов."
        ) from None
    # Не следуем редиректам с ключом, соединение закрывается после выполнения команды.
    with httpx.Client(timeout=httpx.Timeout(timeout, connect=5)) as client:
        yield Orchestrator(
            GatewayLLM(
                client,
                api_key=key,
                base_url=base_url,
                model=model,
                max_tokens=output_tokens,
                reasoning_effort=effort or None,
            ),
            CompanyNewsTools(),
            review_llm=GatewayLLM(
                client,
                api_key=key,
                base_url=base_url,
                model=model,
                max_tokens=output_tokens,
                reasoning_effort=review_effort or None,
            )
            if review_effort != effort
            else None,
            strategy_llm=GatewayLLM(
                client,
                api_key=key,
                base_url=base_url,
                model=model,
                max_tokens=output_tokens,
                reasoning_effort=strategy_effort or None,
            )
            if strategy_effort != effort
            else None,
            max_total_tokens=total_tokens or None,
            max_schema_repairs=schema_repairs,
            partial_on_model_error=True,
            publish_report=True,
            grounded=pipeline in {"expert", "grounded"},
            expert_pipeline=pipeline == "expert",
        )

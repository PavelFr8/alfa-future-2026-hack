"""LangChain prompt pipeline backed by the case gateway and bounded HTTP retries."""

import hashlib
import json
import time
from dataclasses import dataclass, field
from typing import Protocol

import httpx
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableLambda

# Паузы перед повторами: обрыв связи или перегрузка шлюза обычно проходят за секунды.
RETRY_PAUSES = (1, 4)
# Шлюз не повторяет ответы даже при temperature=0: шесть одинаковых запросов дали три разных
# ответа. Постоянный seed делает самый частый ответ чуть чаще, но повторяемость даёт только
# кэш: на тот же запрос — тот же ответ.
SEED = 7


class ReplyCache(Protocol):
    def get(self, key: str) -> dict | None: ...

    def set(self, key: str, value: dict) -> None: ...

    def delete(self, key: str) -> None: ...


class AgentError(Exception):
    """Ошибка анализа, пригодная для вывода без ключей и тела ответа провайдера."""


class GatewayUnavailable(AgentError):
    """Transient transport or capacity failure; authorization errors stay fatal."""


class CompletionError(AgentError):
    """The provider responded, but its content cannot be used as a complete object."""


@dataclass(frozen=True)
class Completion:
    data: dict
    usage: dict = field(default_factory=dict)


class InvalidJSONCompletion(CompletionError):
    """A completed response whose JSON envelope cannot be parsed."""


class GatewayLLM:
    def __init__(
        self,
        client: httpx.Client,
        *,
        api_key: str,
        base_url: str,
        model: str,
        max_tokens: int = 5000,
        reasoning_effort: str | None = None,
        cache: ReplyCache | None = None,
    ):
        self.client = client
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.max_tokens = max_tokens
        self.reasoning_effort = reasoning_effort
        self.cache = cache
        self.chain = ChatPromptTemplate.from_messages(
            [
                ("system", "{system}"),
                ("human", "{payload}"),
            ]
        ) | RunnableLambda(self._request)

    def complete(self, system: str, payload: dict) -> Completion:
        """Invoke LangChain without automatic model retries or external tracing.

        С кэшем одинаковый запрос получает прежний ответ вместе с прежним расходом токенов:
        тот же бриф проходит граф тем же путём и даёт ту же сводку.
        """
        key = self._cache_key(system, payload)
        if self.cache is not None and (cached := self.cache.get(key)) is not None:
            return Completion(data=cached["data"], usage=cached["usage"])
        reply = self.chain.invoke(
            {
                "system": system,
                "payload": json.dumps(payload, ensure_ascii=False),
            },
            config={"callbacks": []},
        )
        if self.cache is not None:
            self.cache.set(key, {"data": reply.data, "usage": reply.usage})
        return reply

    def discard(self, system: str, payload: dict) -> None:
        """Do not replay a JSON object that failed the caller's schema validation."""
        if self.cache is not None:
            self.cache.delete(self._cache_key(system, payload))

    def _cache_key(self, system: str, payload: dict) -> str:
        request = [
            self.base_url,
            self.api_key,
            self.model,
            self.max_tokens,
            self.reasoning_effort,
            system,
            payload,
        ]
        text = json.dumps(request, ensure_ascii=False, sort_keys=True)
        return "llm:" + hashlib.sha256(text.encode()).hexdigest()

    def _request(self, prompt) -> Completion:
        messages = prompt.to_messages()
        for pause in (*RETRY_PAUSES, None):
            callback = getattr(self, "before_request", None)
            if callback:
                callback()
            try:
                response = self.client.post(
                    f"{self.base_url}/chat/completions",
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    json={
                        "model": self.model,
                        "messages": [
                            {"role": "system", "content": messages[0].content},
                            {
                                "role": "user",
                                "content": messages[1].content,
                            },
                        ],
                        "temperature": 0,
                        "seed": SEED,
                        "max_tokens": self.max_tokens,
                        "response_format": {"type": "json_object"},
                        **(
                            {"reasoning_effort": self.reasoning_effort}
                            if self.reasoning_effort is not None
                            else {}
                        ),
                    },
                )
            except httpx.HTTPError as error:
                if pause is not None:
                    time.sleep(pause)
                    continue
                raise GatewayUnavailable(
                    f"LLM-шлюз недоступен или не ответил вовремя ({type(error).__name__})."
                ) from None
            if response.status_code in (429, 500, 502, 503, 504) and pause is not None:
                time.sleep(pause)
                continue
            if response.status_code in (429, 500, 502, 503, 504):
                raise GatewayUnavailable(f"LLM-шлюз вернул HTTP {response.status_code}.")
            if response.is_error:
                raise AgentError(f"LLM-шлюз вернул HTTP {response.status_code}.")
            break

        try:
            body = response.json()
            choice = body["choices"][0]
            if choice.get("finish_reason") != "stop":
                reason = choice.get("finish_reason")
                detail = (
                    "достигнут лимит ответа" if reason == "length" else "нет признака завершения"
                )
                raise CompletionError(f"Ответ LLM не завершён ({detail}): анализ остановлен.")
            data = json.loads(choice["message"]["content"])
            if not isinstance(data, dict):
                raise ValueError
            usage = body.get("usage") or {}
            return Completion(
                data=data,
                usage={
                    key: value
                    for key, value in usage.items()
                    if key in ("prompt_tokens", "completion_tokens", "total_tokens")
                    and type(value) is int
                    and value >= 0
                },
            )
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            raise InvalidJSONCompletion("LLM вернула некорректный JSON-ответ.") from None

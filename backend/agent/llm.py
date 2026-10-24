"""LangChain prompt pipeline backed by the case gateway and bounded HTTP retries."""

import json
import time
from dataclasses import dataclass, field

import httpx
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableLambda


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
    ):
        self.client = client
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.max_tokens = max_tokens
        self.reasoning_effort = reasoning_effort
        self.chain = ChatPromptTemplate.from_messages(
            [
                ("system", "{system}"),
                ("human", "{payload}"),
            ]
        ) | RunnableLambda(self._request)

    def complete(self, system: str, payload: dict) -> Completion:
        """Invoke LangChain without automatic model retries or external tracing."""
        return self.chain.invoke(
            {
                "system": system,
                "payload": json.dumps(payload, ensure_ascii=False),
            },
            config={"callbacks": []},
        )

    def _request(self, prompt) -> Completion:
        messages = prompt.to_messages()
        for attempt in range(2):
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
                        "max_tokens": self.max_tokens,
                        "response_format": {"type": "json_object"},
                        **(
                            {"reasoning_effort": self.reasoning_effort}
                            if self.reasoning_effort is not None
                            else {}
                        ),
                    },
                )
            except httpx.HTTPError:
                if attempt == 0:
                    time.sleep(1)
                    continue
                raise GatewayUnavailable("LLM-шлюз недоступен или не ответил вовремя.") from None
            if response.status_code in (429, 500, 502, 503, 504) and attempt == 0:
                time.sleep(1)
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
                raise CompletionError("Ответ LLM не завершён: анализ остановлен.")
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

import json

import httpx
import pytest

from agent.llm import AgentError, GatewayLLM


def response(content='{"facts": []}', **overrides):
    return {
        "choices": [{"finish_reason": "stop", "message": {"content": content}}],
        "usage": {"total_tokens": 20, "unexpected": "not copied"},
        **overrides,
    }


def test_gateway_request_and_usage():
    def handle(request):
        assert request.url == "https://gateway.example/v1/chat/completions"
        assert request.headers["authorization"] == "Bearer test-secret"
        body = json.loads(request.content)
        assert body["response_format"] == {"type": "json_object"}
        assert body["max_tokens"] == 5000
        assert body["messages"][0] == {"role": "system", "content": "system prompt"}
        assert json.loads(body["messages"][1]["content"]) == {"text": "новости"}
        return httpx.Response(200, json=response())

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        result = GatewayLLM(
            client, api_key="test-secret", base_url="https://gateway.example/v1/", model="model"
        ).complete("system prompt", {"text": "новости"})
    assert result.data == {"facts": []}
    assert result.usage == {"total_tokens": 20}


@pytest.mark.parametrize(
    "body",
    [
        response("not json"),
        response("[]"),
        {"choices": []},
        response(choices=[{"finish_reason": "length", "message": {"content": "{}"}}]),
    ],
)
def test_invalid_or_truncated_completion_is_not_accepted(body):
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, json=body))) as c:
        with pytest.raises(AgentError):
            GatewayLLM(c, api_key="secret", base_url="https://example.org", model="m").complete(
                "system", {}
            )


@pytest.mark.parametrize("status", [401, 403, 400])
def test_errors_do_not_expose_provider_body_or_secret(status):
    with httpx.Client(
        transport=httpx.MockTransport(lambda _: httpx.Response(status, text="secret from provider"))
    ) as c:
        with pytest.raises(AgentError, match=f"HTTP {status}") as error:
            GatewayLLM(c, api_key="secret", base_url="https://example.org", model="m").complete(
                "system", {}
            )
    assert "secret" not in str(error.value)


def test_transient_failure_has_bounded_retry(monkeypatch):
    monkeypatch.setattr("agent.llm.time.sleep", lambda _: None)
    calls = []

    def handle(request):
        calls.append(request)
        return httpx.Response(503, text="secret")

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(AgentError, match="HTTP 503"):
            GatewayLLM(
                client, api_key="secret", base_url="https://example.org", model="m"
            ).complete("system", {})
    assert len(calls) == 3


def test_network_failure_is_sanitized(monkeypatch):
    monkeypatch.setattr("agent.llm.time.sleep", lambda _: None)

    def handle(request):
        raise httpx.ReadTimeout("secret", request=request)

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(AgentError) as error:
            GatewayLLM(
                client, api_key="secret", base_url="https://example.org", model="m"
            ).complete("system", {})
    assert "secret" not in str(error.value)


def test_reasoning_effort_is_explicit_for_cost_control():
    def handle(request):
        body = json.loads(request.content)
        assert body["reasoning_effort"] == "none"
        assert body["max_tokens"] == 3000
        return httpx.Response(200, json=response())

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        result = GatewayLLM(
            client,
            api_key="test",
            base_url="https://example.org",
            model="deepseek/test",
            reasoning_effort="none",
            max_tokens=3000,
        ).complete("system", {})
    assert result.data == {"facts": []}


@pytest.mark.parametrize("status", [429, 500, 502, 503, 504])
def test_temporary_status_is_retried_and_classified_as_unavailable(monkeypatch, status):
    from agent.llm import GatewayUnavailable

    monkeypatch.setattr("agent.llm.time.sleep", lambda _: None)
    calls = []

    def handle(request):
        calls.append(request)
        return httpx.Response(status, text="provider body must not be exposed")

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(GatewayUnavailable, match=f"HTTP {status}"):
            GatewayLLM(client, api_key="test", base_url="https://example.org", model="m").complete(
                "system", {}
            )
    assert len(calls) == 3


def test_gateway_checks_cancellation_before_retry(monkeypatch):
    from apps.summaries.application.progress import RunCancelled

    monkeypatch.setattr("agent.llm.time.sleep", lambda _: None)
    calls, ticks = [], []

    def handle(request):
        calls.append(request)
        return httpx.Response(503)

    def before_request():
        ticks.append(True)
        if len(ticks) == 2:
            raise RunCancelled()

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        gateway = GatewayLLM(client, api_key="test", base_url="https://example.org", model="m")
        gateway.before_request = before_request
        with pytest.raises(RunCancelled):
            gateway.complete("system", {})
    assert len(calls) == 1
    assert len(ticks) == 2


class DictCache:
    def __init__(self) -> None:
        self.values: dict[str, dict] = {}

    def get(self, key: str) -> dict | None:
        return self.values.get(key)

    def set(self, key: str, value: dict) -> None:
        self.values[key] = value


def test_same_request_gets_the_same_reply_from_the_cache():
    calls = []

    def handle(request):
        calls.append(request)
        return httpx.Response(200, json=response(json.dumps({"answer": len(calls)})))

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        llm = GatewayLLM(
            client, api_key="k", base_url="https://example.org", model="m", cache=DictCache()
        )
        first = llm.complete("system", {"question": "ставка"})
        again = llm.complete("system", {"question": "ставка"})
        other = llm.complete("system", {"question": "курс"})

    assert first == again
    assert first.data == {"answer": 1}
    assert other.data == {"answer": 2}
    assert len(calls) == 2
    assert json.loads(calls[0].content)["seed"] == json.loads(calls[1].content)["seed"]


def test_cache_does_not_cross_gateway_credentials_or_company_context():
    cache, calls = DictCache(), []

    def handle(request):
        calls.append(request)
        return httpx.Response(200, json=response(json.dumps({"answer": len(calls)})))

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        first = GatewayLLM(
            client, api_key="one", base_url="https://one.example", model="m", cache=cache
        )
        other_key = GatewayLLM(
            client, api_key="two", base_url="https://one.example", model="m", cache=cache
        )
        other_gateway = GatewayLLM(
            client, api_key="one", base_url="https://two.example", model="m", cache=cache
        )
        assert first.complete("system", {"company": "A"}).data == {"answer": 1}
        assert other_key.complete("system", {"company": "A"}).data == {"answer": 2}
        assert other_gateway.complete("system", {"company": "A"}).data == {"answer": 3}
        assert first.complete("system", {"company": "B"}).data == {"answer": 4}
        assert first.complete("system", {"company": "A"}).data == {"answer": 1}


def test_review_and_strategy_clients_remain_uncached_when_efforts_match(monkeypatch):
    from agent.container import analysis_runner

    for key, value in {
        "LLM_API_KEY": "test-key",
        "LLM_BASE_URL": "https://gateway.example/v1",
        "LLM_MODEL": "z-ai/glm-5.3-flash",
        "LLM_REASONING_EFFORT": "none",
        "LLM_REVIEW_REASONING_EFFORT": "none",
        "LLM_STRATEGY_REASONING_EFFORT": "none",
    }.items():
        monkeypatch.setenv(key, value)
    with analysis_runner() as runner:
        assert runner.llm.cache is not None
        assert runner.review_llm is not runner.llm
        assert runner.strategy_llm is not runner.llm
        assert runner.review_llm.cache is None
        assert runner.strategy_llm.cache is None


def test_rejected_schema_reply_can_be_evicted_from_cache():
    cache = DictCache()
    cache.delete = lambda key: cache.values.pop(key, None)
    llm = GatewayLLM(None, api_key="k", base_url="https://example.org", model="m", cache=cache)
    key = llm._cache_key("system", {"company": "one"})
    cache.set(key, {"data": {"invalid": True}, "usage": {}})
    llm.discard("system", {"company": "one"})
    assert cache.get(key) is None

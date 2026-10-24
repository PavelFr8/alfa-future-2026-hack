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
    assert len(calls) == 2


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
    assert len(calls) == 2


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

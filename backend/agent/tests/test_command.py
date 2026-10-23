import json
from contextlib import contextmanager
from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from agent.container import analysis_runner
from agent.llm import AgentError
from agent.orchestrator import Orchestrator
from agent.tests.test_orchestrator import (
    ADVICE,
    ANALYSIS,
    APPROVED,
    PLAN,
    RESEARCH,
    FakeLLM,
    FakeTools,
)


def runner():
    return Orchestrator(FakeLLM([PLAN, RESEARCH, ANALYSIS, ADVICE, APPROVED]), FakeTools())


def test_command_outputs_json_and_can_save_report(monkeypatch, tmp_path):
    @contextmanager
    def fake_runner():
        yield runner()

    monkeypatch.setattr(
        "apps.analysis.management.commands.analyze_company.analysis_runner", fake_runner
    )
    stdout = StringIO()
    call_command("analyze_company", "U_1", stdout=stdout)
    assert json.loads(stdout.getvalue())["company_id"] == "U_1"
    output = tmp_path / "report.json"
    call_command("analyze_company", "U_1", output=output, stdout=StringIO(), stderr=StringIO())
    assert (
        json.loads(output.read_text(encoding="utf-8"))["facts"][0]["statement"]
        == RESEARCH["facts"][0]["statement"]
    )


def test_command_invalid_limit_does_not_require_key():
    with pytest.raises(CommandError, match="--limit"):
        call_command("analyze_company", "U_1", limit=21)


def test_missing_key_is_clear(monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    with pytest.raises(CommandError, match="LLM_API_KEY"):
        call_command("analyze_company", "U_1")


@pytest.mark.parametrize(
    "model,url,timeout",
    [
        ("not-approved", "https://example.org/v1", "60"),
        ("deepseek/deepseek-v4.1-flash", "http://example.org/v1", "60"),
        ("deepseek/deepseek-v4.1-flash", "https://example.org/v1", "0"),
        ("deepseek/deepseek-v4.1-flash", "https://example.org/v1", "nan"),
    ],
)
def test_configuration_rejected_before_network(monkeypatch, model, url, timeout):
    monkeypatch.setenv("LLM_API_KEY", "test")
    monkeypatch.setenv("LLM_MODEL", model)
    monkeypatch.setenv("LLM_BASE_URL", url)
    monkeypatch.setenv("LLM_TIMEOUT_SECONDS", timeout)
    with pytest.raises(AgentError), analysis_runner():
        pytest.fail("Invalid configuration was accepted")

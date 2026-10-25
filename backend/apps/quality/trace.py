"""Журнал вызовов модели из trace отчёта — в виде, который эксперт читает без JSON."""

from dataclasses import dataclass

ROLES = {
    "planner": "Планировщик",
    "researcher": "Исследователь: факты из статей",
    "news_expert": "Эксперт по событию",
    "reasoner": "Аналитик профиля",
    "reasoned_reviewer": "Ревьюер экспертных выводов",
    "strategist": "Стратег",
    "strategy_reviewer": "Ревьюер стратегии",
    "followup": "Ответ на вопрос",
    "followup_reviewer": "Ревьюер ответа",
}
SHORT_HASH = 12


@dataclass(frozen=True)
class ModelCall:
    role: str
    model: str
    prompt: str
    cards: str
    prompt_tokens: int
    completion_tokens: int
    seconds: float
    failed: bool


@dataclass(frozen=True)
class CallLog:
    calls: tuple[ModelCall, ...]
    total_tokens: int
    total_seconds: float


def model_calls(trace: list[dict]) -> CallLog:
    calls = []
    for item in trace:
        if "role" not in item or "model" not in item:
            continue
        usage = item.get("usage") or {}
        prompt_hash = item.get("prompt_sha256", "")[:SHORT_HASH]
        calls.append(
            ModelCall(
                role=ROLES.get(item["role"], item["role"]),
                model=item["model"],
                prompt=f"{item.get('prompt_version', '')} · {prompt_hash}",
                cards=", ".join(item.get("card_ids", [])),
                prompt_tokens=usage.get("prompt_tokens", 0),
                completion_tokens=usage.get("completion_tokens", 0),
                seconds=round(item.get("duration_ms", 0) / 1000, 1),
                # Сбой, после которого этап переспросили и получили ответ, — не сбой сводки.
                failed=bool(item.get("error")) and not item.get("recovered"),
            )
        )
    return CallLog(
        calls=tuple(calls),
        total_tokens=sum(call.prompt_tokens + call.completion_tokens for call in calls),
        total_seconds=round(sum(call.seconds for call in calls), 1),
    )

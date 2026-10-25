"""Safe, terminal stage failures; recording a failure never invokes the model."""

import httpx

from agent.grounding import CHECK_DIMENSIONS


def record_stage_failure(trace, role, error, card_ids=()):
    if isinstance(error, (TimeoutError, httpx.TimeoutException)):
        code, detail = "timeout", "Этап не завершён: превышено время ожидания."
    elif isinstance(error, httpx.HTTPError):
        code, detail = "transport_error", "Этап не завершён: ошибка связи с моделью."
    elif isinstance(error, (ValueError, TypeError, KeyError)):
        code, detail = "invalid_response", "Этап не завершён: некорректный ответ модели."
    else:
        code, detail = "internal_error", "Этап не завершён из-за внутренней ошибки."
    trace.append(
        {
            "role": role,
            "error": code,
            "exception_type": type(error).__name__,
            "card_ids": list(card_ids),
            "detail": detail,
        }
    )
    return detail


def unavailable_review(card_ids, reason):
    return {
        "approved_fact_ids": [],
        "assessments": [
            {
                "id": identifier,
                **{key: {"supported": False, "reason": reason} for key in CHECK_DIMENSIONS},
            }
            for identifier in sorted(card_ids)
        ],
        "issues": [reason],
    }

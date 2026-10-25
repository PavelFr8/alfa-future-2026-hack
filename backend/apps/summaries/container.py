"""Сборка сервиса сводок из настоящих частей. Тесты подменяют его через use_runner()."""

import os
from concurrent.futures import Executor
from functools import cache

from apps.news.application.executors import DatabaseThreadPool
from apps.news.container import NewsParser, get_parser

from .application.answer_pipeline import AnswerPipeline
from .application.brief import SummaryAgent
from .application.runs import RunQueue, RunService
from .application.summary_pipeline import SummaryPipeline
from .infrastructure.draft_agent import DraftAgent
from .infrastructure.langgraph_agent import LangGraphAgent

# Сколько сводок готовится одновременно в одном процессе. Упирается в лимиты LLM-шлюза:
# сводка — около десяти обращений к модели за минуту. Остальные ждут и видят своё место.
SUMMARY_THREADS = int(os.environ.get("SUMMARY_CONCURRENCY", "4"))
# Ответы на вопросы короткие и не должны стоять в очереди за сводками.
ANSWER_THREADS = 4
# Внутри сводки параллельно скачиваются тексты статей.
STEP_THREADS = 8


def build_runner(
    *,
    parser: NewsParser,
    agent: SummaryAgent,
    summary_queue: RunQueue,
    answer_queue: RunQueue,
    step_executor: Executor,
) -> RunService:
    return RunService(
        summaries=SummaryPipeline(parser=parser, agent=agent, executor=step_executor),
        answers=AnswerPipeline(parser=parser, agent=agent),
        summary_queue=summary_queue,
        answer_queue=answer_queue,
    )


_replacement: RunService | None = None


def get_runner() -> RunService:
    return _replacement or _default_runner()


def use_runner(runner: RunService | None) -> None:
    """Подменяет сервис (в тестах); None возвращает настоящий."""
    global _replacement
    _replacement = runner


def _summary_agent() -> SummaryAgent:
    # С ключом шлюза LLM сводки пишет ИИ-агент из backend/agent, без ключа — черновой.
    if os.environ.get("LLM_API_KEY", "").strip():
        return LangGraphAgent()
    return DraftAgent()


def _queue(threads: int) -> RunQueue:
    # Места в очереди пишет один отдельный поток: так сообщения идут по порядку.
    return RunQueue(DatabaseThreadPool(threads), threads, announcer=DatabaseThreadPool(1))


@cache
def _default_runner() -> RunService:
    return build_runner(
        parser=get_parser(),
        agent=_summary_agent(),
        summary_queue=_queue(SUMMARY_THREADS),
        answer_queue=_queue(ANSWER_THREADS),
        step_executor=DatabaseThreadPool(STEP_THREADS),
    )

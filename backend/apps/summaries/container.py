"""Сборка сервиса сводок из настоящих частей. Тесты подменяют его через use_runner()."""

from concurrent.futures import Executor
from functools import cache

from apps.news.application.executors import DatabaseThreadPool
from apps.news.container import NewsParser, get_parser

from .application.answer_pipeline import AnswerPipeline
from .application.brief import SummaryAgent
from .application.runs import RunService
from .application.summary_pipeline import SummaryPipeline
from .infrastructure.draft_agent import DraftAgent

# Одновременных работ немного, а внутри каждой темы и статьи грузятся параллельно.
RUN_THREADS = 4
STEP_THREADS = 8


def build_runner(
    *, parser: NewsParser, agent: SummaryAgent, executor: Executor, step_executor: Executor
) -> RunService:
    return RunService(
        summaries=SummaryPipeline(parser=parser, agent=agent, executor=step_executor),
        answers=AnswerPipeline(parser=parser, agent=agent),
        executor=executor,
    )


_replacement: RunService | None = None


def get_runner() -> RunService:
    return _replacement or _default_runner()


def use_runner(runner: RunService | None) -> None:
    """Подменяет сервис (в тестах); None возвращает настоящий."""
    global _replacement
    _replacement = runner


@cache
def _default_runner() -> RunService:
    # Настоящий агент появится здесь вместо DraftAgent: контракт — в application/brief.py.
    return build_runner(
        parser=get_parser(),
        agent=DraftAgent(),
        executor=DatabaseThreadPool(RUN_THREADS),
        step_executor=DatabaseThreadPool(STEP_THREADS),
    )

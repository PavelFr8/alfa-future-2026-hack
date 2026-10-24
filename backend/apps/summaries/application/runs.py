"""Работы агента: запуск в фоне, повтор по request_id, остановка, итог шагов для истории."""

import logging
import uuid
from collections.abc import Callable
from concurrent.futures import Executor
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

from ..models import Message, Run, RunEvent, Summary
from .answer_pipeline import AnswerPipeline
from .progress import RunCancelled, RunProgress, StepFailed, StepStatus
from .summary_pipeline import SummaryPipeline

logger = logging.getLogger(__name__)

TERMINAL_EVENTS = frozenset({"result", "error", "cancelled"})
GENERIC_ERROR = "Что-то пошло не так. Попробуйте ещё раз."
# Работа без новых событий дольше этого считается оборванной: например, перезапустили сервер.
STALL_TIMEOUT = timedelta(minutes=5)
# Остановленная работа сама пишет итоговое событие на следующем шаге; если за минуту
# не написала, её процесса уже нет, и событие пишет тот, кто читает стрим.
CANCEL_GRACE = timedelta(minutes=1)
CANCELLED_MESSAGE = "Остановлено по вашей просьбе."

Work = Callable[[Run, RunProgress], dict]


class RunService:
    def __init__(
        self, *, summaries: SummaryPipeline, answers: AnswerPipeline, executor: Executor
    ) -> None:
        self._summaries = summaries
        self._answers = answers
        self._executor = executor

    def start_summary(self, user, request_id: uuid.UUID) -> Run:
        existing = Run.objects.filter(user=user, request_id=request_id).first()
        if existing is not None:
            return existing
        account = user.client
        try:
            with transaction.atomic():
                summary = Summary.objects.create(
                    user=user, company_id=account.company_id, role=account.role
                )
                run = Run.objects.create(
                    user=user, summary=summary, kind=Run.Kind.SUMMARY, request_id=request_id
                )
                self._announce(run)
        except IntegrityError:
            # Тот же запрос пришёл дважды одновременно: отдаём работу, которую создал первый.
            return Run.objects.get(user=user, request_id=request_id)
        self._executor.submit(self._execute, run.pk, self._summaries.run)
        return run

    def ask(self, user, summary: Summary, request_id: uuid.UUID, text: str) -> Run:
        existing = Run.objects.filter(user=user, request_id=request_id).first()
        if existing is not None:
            return existing
        try:
            with transaction.atomic():
                run = Run.objects.create(
                    user=user, summary=summary, kind=Run.Kind.ANSWER, request_id=request_id
                )
                Message.objects.create(
                    summary=summary, run=run, author=Message.Author.USER, text=text
                )
                self._announce(run)
        except IntegrityError:
            return Run.objects.get(user=user, request_id=request_id)
        self._executor.submit(self._execute, run.pk, self._answers.run)
        return run

    def cancel(self, run: Run) -> bool:
        """Просит работу остановиться. Она заметит это перед следующим шагом; если работа
        уже на финише, она успеет завершиться, и клиент получит результат."""
        stopped = Run.objects.filter(pk=run.pk, status=Run.Status.RUNNING).update(
            status=Run.Status.CANCELLED, finished_at=timezone.now()
        )
        return stopped == 1

    def _announce(self, run: Run) -> None:
        RunProgress(run).emit(
            "started",
            {
                "run_id": run.pk,
                "started_at": run.created_at.isoformat(),
                "kind": run.kind,
                "summary_id": run.summary_id,
                "conversation_id": run.summary.conversation_id,
            },
        )

    def _execute(self, run_id: str, work: Work) -> None:
        run = Run.objects.select_related("summary", "user").get(pk=run_id)
        progress = RunProgress(run)
        try:
            # Пока работа ждала очереди, её могли остановить или закрыть как оборванную.
            progress.check_cancelled()
            result = work(run, progress)
        except RunCancelled:
            if Run.objects.filter(pk=run_id, status=Run.Status.CANCELLED).exists():
                progress.emit("cancelled", {"message": CANCELLED_MESSAGE})
            return
        except StepFailed as error:
            progress.step(error.step, StepStatus.ERROR, str(error))
            self._fail(run, progress, str(error))
            return
        except Exception:
            logger.exception("Работа агента %s упала", run_id)
            self._fail(run, progress, GENERIC_ERROR)
            return
        # Готовый результат важнее запоздавшей остановки. А если работу уже закрыли как
        # оборванную, её стрим закончился ошибкой и результат никто не ждёт.
        finished = Run.objects.filter(
            pk=run_id, status__in=[Run.Status.RUNNING, Run.Status.CANCELLED]
        ).update(status=Run.Status.DONE, finished_at=timezone.now())
        if finished:
            progress.emit("result", result)

    def _fail(self, run: Run, progress: RunProgress, message: str) -> None:
        progress.emit("error", {"message": message, "retryable": True})
        Run.objects.filter(pk=run.pk, status=Run.Status.RUNNING).update(
            status=Run.Status.FAILED, finished_at=timezone.now()
        )


def close_if_abandoned(run_id: str) -> RunEvent | None:
    """Закрывает работу, которую уже некому закончить, и возвращает её итоговое событие.

    Так бывает, если перезапустили сервер: работа без событий дольше STALL_TIMEOUT
    закрывается ошибкой, а остановленная без итогового события — событием cancelled.
    """
    with transaction.atomic():
        run = Run.objects.select_for_update().filter(pk=run_id).first()
        if run is None or run.events.filter(kind__in=TERMINAL_EVENTS).exists():
            return None
        last = run.events.order_by("-seq").first()
        quiet = timezone.now() - last.created_at if last else STALL_TIMEOUT
        if run.status == Run.Status.RUNNING and quiet >= STALL_TIMEOUT:
            run.status, run.finished_at = Run.Status.FAILED, timezone.now()
            run.save(update_fields=["status", "finished_at"])
            kind = "error"
            data = {"message": "Подготовка прервалась. Запустите её ещё раз.", "retryable": True}
        elif run.status == Run.Status.CANCELLED and quiet >= CANCEL_GRACE:
            kind, data = "cancelled", {"message": CANCELLED_MESSAGE}
        else:
            return None
        return RunEvent.objects.create(
            run=run, seq=(last.seq if last else 0) + 1, kind=kind, data=data
        )


def snapshot(run: Run) -> dict:
    """Итог работы для истории: последнее состояние каждого шага и сколько всё заняло."""
    steps: dict[str, dict] = {}
    for event in run.events.filter(kind="step").order_by("seq"):
        step_id = event.data["id"]
        previous = steps.get(step_id, {})
        steps[step_id] = {
            **previous,
            **event.data,
            "started_at": previous.get("started_at") or event.created_at.isoformat(),
            "finished_at": event.created_at.isoformat()
            if event.data.get("status") != "running"
            else None,
        }
    duration_ms = None
    if run.finished_at:
        duration_ms = round((run.finished_at - run.created_at).total_seconds() * 1000)
    error = run.events.filter(kind="error").order_by("-seq").first()
    return {
        "run_id": run.pk,
        "started_at": run.created_at.isoformat(),
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        "kind": run.kind,
        "status": run.status,
        "steps": list(steps.values()),
        "duration_ms": duration_ms,
        "error": error.data.get("message", "") if error else "",
    }

"""Работы агента: запуск в фоне, повтор по request_id, остановка, итог шагов для истории."""

import logging
import threading
import uuid
from collections.abc import Callable
from concurrent.futures import Executor, Future
from datetime import timedelta
from functools import partial

from django.db import IntegrityError, transaction
from django.utils import timezone

from ..models import Message, Run, RunEvent, Summary
from .answer_pipeline import AnswerPipeline
from .progress import RunCancelled, RunProgress, StepFailed, StepStatus
from .summary_pipeline import SummaryPipeline
from .wording import count

logger = logging.getLogger(__name__)

TERMINAL_EVENTS = frozenset({"result", "error", "cancelled"})
GENERIC_ERROR = "Что-то пошло не так. Попробуйте ещё раз."
# Работа без новых событий дольше этого считается оборванной: например, перезапустили сервер.
STALL_TIMEOUT = timedelta(minutes=5)
# Ждущая в очереди работа молчит, пока впереди идут чужие сводки, — даём ей больше времени.
QUEUE_STALL_TIMEOUT = timedelta(minutes=30)
# Остановленная работа сама пишет итоговое событие на следующем шаге; если за минуту
# не написала, её процесса уже нет, и событие пишет тот, кто читает стрим.
CANCEL_GRACE = timedelta(minutes=1)
CANCELLED_MESSAGE = "Остановлено по вашей просьбе."
QUEUE_WORDS = ("запрос", "запроса", "запросов")

Work = Callable[[Run, RunProgress], dict]


class RequestConflict(Exception):
    """The idempotency key already identifies a different operation."""


def _same_request(run: Run, kind: str, summary=None, text=None) -> Run:
    if run.kind != kind or (summary is not None and run.summary_id != summary.pk):
        raise RequestConflict
    if text is not None and not run.messages.filter(author=Message.Author.USER, text=text).exists():
        raise RequestConflict
    return run


class RunQueue:
    """Пул потоков для работ одного вида. Кто ждёт свободного потока, видит своё место.

    Места пишет отдельный поток announcer: по порядку, только изменившиеся и не задерживая
    запрос клиента. Работу, которая ждёт в очереди, стрим закрывает как оборванную не через
    пять минут тишины, а через полчаса (QUEUE_STALL_TIMEOUT).
    """

    def __init__(self, executor: Executor, slots: int, announcer: Executor) -> None:
        self._executor = executor
        self._slots = slots
        self._announcer = announcer
        self._lock = threading.Lock()
        self._waiting: list[str] = []
        self._running = 0
        self._told: dict[str, int] = {}  # сколько работ впереди мы назвали каждой ждущей

    def submit(self, run_id: str, task: Callable[[], None]) -> None:
        with self._lock:
            self._waiting.append(run_id)
            self._announce_places()
        self._executor.submit(self._start, run_id, task)

    def _start(self, run_id: str, task: Callable[[], None]) -> None:
        with self._lock:
            self._waiting.remove(run_id)
            self._running += 1
        try:
            with self._lock:
                if self._told.pop(run_id, None) is not None:
                    self._announce(run_id, StepStatus.DONE, "Очередь подошла").result()
                self._announce_places()
            task()
        finally:
            with self._lock:
                self._running -= 1

    def _announce_places(self) -> None:
        """Сообщает ждущим работам, сколько работ впереди, если это изменилось. Тех, кому
        сейчас достанется свободный поток, не трогает: они не ждут. Зовётся под замком."""
        free = self._slots - self._running
        for at, run_id in enumerate(self._waiting):
            ahead = at - free
            if ahead < 0 or self._told.get(run_id) == ahead:
                continue
            self._told[run_id] = ahead
            detail = (
                f"перед вами {count(ahead, *QUEUE_WORDS)}" if ahead else "ваша очередь следующая"
            )
            self._announce(run_id, StepStatus.RUNNING, "Жду своей очереди", detail)

    def _announce(self, run_id: str, status: StepStatus, title: str, detail: str = "") -> Future:
        return self._announcer.submit(_queue_step, run_id, status, title, detail)


def _queue_step(run_id: str, status: StepStatus, title: str, detail: str = "") -> None:
    """Пишет шаг queue. Сбой здесь не должен ломать очередь, поэтому он уходит только в лог."""
    try:
        run = Run.objects.filter(pk=run_id, status=Run.Status.RUNNING).first()
        if run is not None:
            RunProgress(run).step("queue", status, title, detail)
    except Exception:
        logger.exception("Не удалось сообщить работе %s её место в очереди", run_id)


class RunService:
    def __init__(
        self,
        *,
        summaries: SummaryPipeline,
        answers: AnswerPipeline,
        summary_queue: RunQueue,
        answer_queue: RunQueue,
    ) -> None:
        self._summaries = summaries
        self._answers = answers
        self._summary_queue = summary_queue
        self._answer_queue = answer_queue

    def start_summary(self, user, request_id: uuid.UUID) -> Run:
        existing = Run.objects.filter(user=user, request_id=request_id).first()
        if existing is not None:
            return _same_request(existing, Run.Kind.SUMMARY)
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
            existing = Run.objects.filter(user=user, request_id=request_id).first()
            if existing is None:
                raise
            return _same_request(existing, Run.Kind.SUMMARY)
        self._summary_queue.submit(run.pk, partial(self._execute, run.pk, self._summaries.run))
        return run

    def ask(self, user, summary: Summary, request_id: uuid.UUID, text: str) -> Run:
        existing = Run.objects.filter(user=user, request_id=request_id).first()
        if existing is not None:
            return _same_request(existing, Run.Kind.ANSWER, summary, text)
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
            existing = Run.objects.filter(user=user, request_id=request_id).first()
            if existing is None:
                raise
            return _same_request(existing, Run.Kind.ANSWER, summary, text)
        self._answer_queue.submit(run.pk, partial(self._execute, run.pk, self._answers.run))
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
        stall_timeout = QUEUE_STALL_TIMEOUT if _waits_in_queue(last) else STALL_TIMEOUT
        if run.status == Run.Status.RUNNING and quiet >= stall_timeout:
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


def _waits_in_queue(last: RunEvent | None) -> bool:
    return (
        last is not None
        and last.kind == "step"
        and last.data.get("id") == "queue"
        and last.data.get("status") == StepStatus.RUNNING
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

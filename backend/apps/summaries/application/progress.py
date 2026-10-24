"""События работы агента: шаги, которые видит клиент, пока готовится ответ."""

import threading
import time
from enum import StrEnum

from django.db import transaction
from django.db.models import Max

from ..models import Run, RunEvent


class StepStatus(StrEnum):
    RUNNING = "running"
    DONE = "done"
    WARNING = "warning"  # шаг прошёл, но не идеально: например, сработал запасной источник
    ERROR = "error"
    SKIPPED = "skipped"


class RunCancelled(Exception):
    """Клиент остановил работу."""


class StepFailed(Exception):
    """Шаг не удался так, что продолжать бессмысленно. Текст ошибки видит клиент."""

    def __init__(self, step: str, message: str) -> None:
        super().__init__(message)
        self.step = step


class RunProgress:
    """Записывает события работы в базу. Стрим читает их оттуда, поэтому обрыв соединения
    ничего не ломает: фронт переподключится и дочитает с места, где остановился."""

    def __init__(self, run: Run) -> None:
        self.run = run
        self._lock = threading.Lock()
        self._started: dict[str, float] = {}
        self._last_steps: dict[str, dict] = {}
        self._last_emitted: dict[str, float] = {}

    def emit(self, kind: str, data: dict) -> None:
        # Queue announcements and the worker have separate RunProgress instances.
        # Lock the shared run, also used by close_if_abandoned, before allocating a sequence.
        with self._lock, transaction.atomic():
            Run.objects.select_for_update().get(pk=self.run.pk)
            last = RunEvent.objects.filter(run_id=self.run.pk).aggregate(last=Max("seq"))
            RunEvent.objects.create(
                run_id=self.run.pk, seq=(last["last"] or 0) + 1, kind=kind, data=data
            )

    def step(self, step_id: str, status: StepStatus, title: str, detail: str = "", **extra) -> None:
        """Один шаг можно присылать много раз: фронт обновляет его строку, а не добавляет новую.
        Повторы подавляются на 30 секунд, но долгий этап сохраняет сигнал активности."""
        data = {"id": step_id, "status": status, "title": title, "detail": detail, **extra}
        now = time.monotonic()
        if self._last_steps.get(step_id) == data and (
            status is not StepStatus.RUNNING or now - self._last_emitted.get(step_id, now) < 30
        ):
            return
        self._last_steps[step_id] = dict(data)
        self._last_emitted[step_id] = now
        if status is StepStatus.RUNNING:
            self._started.setdefault(step_id, time.monotonic())
        elif step_id in self._started:
            data["duration_ms"] = round((time.monotonic() - self._started.pop(step_id)) * 1000)
        self.emit("step", data)

    def check_cancelled(self) -> None:
        """Останавливает работу, если её отменили или уже закрыли как оборванную."""
        if not Run.objects.filter(pk=self.run.pk, status=Run.Status.RUNNING).exists():
            raise RunCancelled

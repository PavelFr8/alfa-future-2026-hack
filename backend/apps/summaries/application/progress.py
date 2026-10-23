"""События работы агента: шаги, которые видит клиент, пока готовится ответ."""

import threading
import time
from enum import StrEnum

from django.db import IntegrityError, transaction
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
        self._seq = run.events.count()
        self._lock = threading.Lock()
        self._started: dict[str, float] = {}
        self._last_steps: dict[str, dict] = {}

    def emit(self, kind: str, data: dict) -> None:
        with self._lock:
            try:
                self._create(kind, data)
            except IntegrityError:
                # Номер уже заняла проверка оборванных работ — пишем следующим после последнего.
                last = RunEvent.objects.filter(run_id=self.run.pk).aggregate(last=Max("seq"))
                self._seq = last["last"] or 0
                self._create(kind, data)

    def _create(self, kind: str, data: dict) -> None:
        self._seq += 1
        with transaction.atomic():
            RunEvent.objects.create(run_id=self.run.pk, seq=self._seq, kind=kind, data=data)

    def step(self, step_id: str, status: StepStatus, title: str, detail: str = "", **extra) -> None:
        """Один шаг можно присылать много раз: фронт обновляет его строку, а не добавляет новую.
        Повтор без изменений не пишется: счётчики поиска обновляются каждую секунду."""
        data = {"id": step_id, "status": status, "title": title, "detail": detail, **extra}
        if self._last_steps.get(step_id) == data:
            return
        self._last_steps[step_id] = dict(data)
        if status is StepStatus.RUNNING:
            self._started.setdefault(step_id, time.monotonic())
        elif step_id in self._started:
            data["duration_ms"] = round((time.monotonic() - self._started.pop(step_id)) * 1000)
        self.emit("step", data)

    def check_cancelled(self) -> None:
        """Останавливает работу, если её отменили или уже закрыли как оборванную."""
        if not Run.objects.filter(pk=self.run.pk, status=Run.Status.RUNNING).exists():
            raise RunCancelled

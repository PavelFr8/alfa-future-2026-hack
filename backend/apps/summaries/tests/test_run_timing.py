import uuid
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.summaries.application.runs import snapshot
from apps.summaries.models import Run, RunEvent, Summary

pytestmark = pytest.mark.django_db


def test_running_snapshot_keeps_task_start_and_first_step_timestamp(client_user):
    summary = Summary.objects.create(user=client_user, company_id="U_1", role="cfo")
    run = Run.objects.create(
        user=client_user, summary=summary, kind="summary", request_id=uuid.uuid4()
    )
    beginning = timezone.now() - timedelta(seconds=75)
    Run.objects.filter(pk=run.pk).update(created_at=beginning)
    first = RunEvent.objects.create(
        run=run, seq=1, kind="step", data={"id": "expert", "status": "running"}
    )
    RunEvent.objects.filter(pk=first.pk).update(created_at=beginning + timedelta(seconds=5))
    RunEvent.objects.create(run=run, seq=2, kind="step", data={"id": "expert", "status": "running"})
    run.refresh_from_db()
    state = snapshot(run)
    assert state["started_at"] == beginning.isoformat()
    assert state["steps"][0]["started_at"] == (beginning + timedelta(seconds=5)).isoformat()
    assert state["duration_ms"] is None
    assert state["finished_at"] is None


def test_independent_progress_writers_allocate_monotonic_sequences(client_user):
    from apps.summaries.application.progress import RunProgress

    summary = Summary.objects.create(user=client_user, company_id="U_1", role="cfo")
    run = Run.objects.create(
        user=client_user, summary=summary, kind="summary", request_id=uuid.uuid4()
    )
    worker, queue = RunProgress(run), RunProgress(run)
    worker.emit("started", {})
    queue.emit("step", {"id": "queue"})
    worker.emit("step", {"id": "expert"})
    assert list(run.events.order_by("seq").values_list("seq", flat=True)) == [1, 2, 3]


def test_delayed_queue_announcement_does_not_follow_terminal_result(client_user):
    from apps.summaries.application.progress import StepStatus
    from apps.summaries.application.runs import _queue_step

    summary = Summary.objects.create(user=client_user, company_id="U_1", role="cfo")
    run = Run.objects.create(
        user=client_user,
        summary=summary,
        kind="summary",
        request_id=uuid.uuid4(),
        status=Run.Status.DONE,
    )
    _queue_step(run.pk, StepStatus.RUNNING, "Жду своей очереди")
    assert not run.events.exists()


def test_duplicate_running_step_keeps_heartbeat_for_gateway_retry(client_user, monkeypatch):
    from apps.summaries.application.progress import RunProgress, StepStatus

    summary = Summary.objects.create(user=client_user, company_id="U_1", role="cfo")
    run = Run.objects.create(
        user=client_user, summary=summary, kind="summary", request_id=uuid.uuid4()
    )
    progress = RunProgress(run)
    now = [0]
    monkeypatch.setattr("apps.summaries.application.progress.time.monotonic", lambda: now[0])
    progress.step("expert", StepStatus.RUNNING, "Проверяю анализ")
    now[0] = 1
    progress.step("expert", StepStatus.RUNNING, "Проверяю анализ")
    assert run.events.count() == 1
    now[0] = 180
    progress.step("expert", StepStatus.RUNNING, "Проверяю анализ")
    assert run.events.count() == 2

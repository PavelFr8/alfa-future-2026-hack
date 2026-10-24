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

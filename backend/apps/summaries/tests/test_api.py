import json
import uuid
from datetime import timedelta

import pytest
from asgiref.sync import async_to_sync
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import ClientAccount, Role
from apps.summaries.application.runs import close_if_abandoned
from apps.summaries.models import Message, Run, RunEvent, Summary

pytestmark = pytest.mark.django_db

STREAM = {"HTTP_ACCEPT": "text/event-stream"}


def read_stream(response) -> list[tuple[str, dict]]:
    async def collect() -> list[bytes]:
        return [chunk async for chunk in response.streaming_content]

    body = b"".join(async_to_sync(collect)()).decode()
    events = []
    for block in body.split("\n\n"):
        fields = dict(
            line.split(": ", 1) for line in block.splitlines() if not line.startswith(":")
        )
        if "event" in fields:
            events.append((fields["event"], json.loads(fields["data"])))
    return events


def start(client: APIClient, request_id: uuid.UUID | None = None, **headers):
    body = {"request_id": str(request_id or uuid.uuid4())}
    return client.post("/api/v1/summaries/", body, format="json", **headers)


def ready_summary(client: APIClient) -> dict:
    """В тестах работа выполняется сразу, поэтому после запуска сводка уже готова."""
    summary_id = start(client).json()["summary_id"]
    return client.get(f"/api/v1/summaries/{summary_id}/").json()["result"]


def test_summary_streams_steps_then_result(runner, client_api, company_news):
    response = start(client_api, **STREAM)

    assert response["Content-Type"].startswith("text/event-stream")
    assert response["X-Accel-Buffering"] == "no"
    events = read_stream(response)
    assert events[0][0] == "started"
    assert {kind for kind, _ in events[1:-1]} == {"step"}
    assert events[-1][0] == "result"
    assert events[-1][1]["title"] == "Оптовая торговля напитками: 2 риска и 1 возможность"


def test_json_clients_get_ids_at_once_and_read_the_result_later(runner, client_api, company_news):
    response = start(client_api)

    assert response.status_code == 202
    started = response.json()
    assert started["run_id"].startswith("run_")
    detail = client_api.get(f"/api/v1/summaries/{started['summary_id']}/").json()
    assert detail["result"]["sources"]


def test_failed_summary_is_visible_in_its_run(runner, client_api):
    summary_id = start(client_api).json()["summary_id"]

    detail = client_api.get(f"/api/v1/summaries/{summary_id}/").json()

    assert detail["result"] is None
    assert detail["run"]["status"] == "failed"


@pytest.mark.parametrize("last_id", ["²", "9" * 10000, "2147483648", "9999999999", "-1"])
def test_strange_last_event_id_reads_from_the_start(runner, client_api, company_news, last_id):
    request_id = uuid.uuid4()
    first = read_stream(start(client_api, request_id, **STREAM))
    run = Run.objects.get(request_id=request_id)

    again = read_stream(
        client_api.get(f"/api/v1/runs/{run.pk}/events/", HTTP_LAST_EVENT_ID=last_id, **STREAM)
    )

    assert again == first


def test_request_id_cannot_be_reused_for_a_different_operation(runner, client_api, company_news):
    request_id = uuid.uuid4()
    summary_id = start(client_api, request_id).json()["summary_id"]
    before = (Run.objects.count(), Message.objects.count())
    response = client_api.post(
        f"/api/v1/summaries/{summary_id}/messages/",
        {"request_id": str(request_id), "message": "Что со ставкой?"},
        format="json",
    )
    assert response.status_code == 409
    assert (Run.objects.count(), Message.objects.count()) == before


def test_question_retry_checks_summary_and_text(runner, client_api, company_news):
    first_summary = start(client_api).json()["summary_id"]
    other_summary = start(client_api).json()["summary_id"]
    request_id = uuid.uuid4()
    body = {"request_id": str(request_id), "message": "Что со ставкой?"}
    endpoint = f"/api/v1/summaries/{first_summary}/messages/"
    first = client_api.post(endpoint, body, format="json")
    assert first.status_code == 202
    before = (Run.objects.count(), Message.objects.count())
    again = client_api.post(endpoint, body, format="json")
    assert again.json()["run_id"] == first.json()["run_id"]
    changed = client_api.post(endpoint, {**body, "message": "Другой вопрос"}, format="json")
    moved = client_api.post(
        f"/api/v1/summaries/{other_summary}/messages/",
        body,
        format="json",
    )
    assert changed.status_code == moved.status_code == 409
    assert start(client_api, request_id).status_code == 409
    assert (Run.objects.count(), Message.objects.count()) == before


def test_reconnect_reads_only_the_missed_events(runner, client_api, company_news):
    request_id = uuid.uuid4()
    first = read_stream(start(client_api, request_id, **STREAM))
    run = Run.objects.get(request_id=request_id)

    rest = read_stream(
        client_api.get(f"/api/v1/runs/{run.pk}/events/", HTTP_LAST_EVENT_ID="3", **STREAM)
    )

    assert rest == first[3:]


def test_history_and_detail_show_how_the_summary_was_made(runner, client_api, company_news):
    summary = ready_summary(client_api)

    history = client_api.get("/api/v1/summaries/").json()
    detail = client_api.get(f"/api/v1/summaries/{summary['id']}/").json()

    assert history == [
        {
            "id": summary["id"],
            "title": summary["title"],
            "created_at": history[0]["created_at"],
            "status": "done",
        }
    ]
    assert detail["result"] == summary
    assert detail["run"]["status"] == "done"
    assert [step["id"] for step in detail["run"]["steps"]][0] == "profile"
    assert detail["messages"] == []
    assert detail["pending_run_id"] is None


def test_other_clients_cannot_see_someone_elses_summary(
    runner, client_api, company_news, django_user_model
):
    summary = ready_summary(client_api)
    run = Run.objects.get()
    stranger = django_user_model.objects.create_user(username="other", password="x" * 12)
    ClientAccount.objects.create(user=stranger, company_id="U_2", company_title="—", role=Role.CEO)
    other = APIClient()
    other.force_authenticate(stranger)

    assert other.get(f"/api/v1/summaries/{summary['id']}/").status_code == 404
    assert other.get(f"/api/v1/runs/{run.pk}/events/", **STREAM).status_code == 404
    assert other.post(f"/api/v1/runs/{run.pk}/cancel/").status_code == 404
    assert other.get("/api/v1/summaries/").json() == []


def test_question_streams_answer_with_numbered_sources(runner, client_api, company_news):
    summary = ready_summary(client_api)
    body = {"request_id": str(uuid.uuid4()), "message": "Что с ключевой ставкой?"}

    events = read_stream(
        client_api.post(
            f"/api/v1/summaries/{summary['id']}/messages/", body, format="json", **STREAM
        )
    )

    kind, payload = events[-1]
    assert kind == "result"
    assert payload["message"]["author"] == "assistant"
    assert "[1]" in payload["message"]["text"]
    assert payload["message"]["sources"][0]["publisher"] in {"Интерфакс", "РБК"}
    messages = client_api.get(f"/api/v1/summaries/{summary['id']}/").json()["messages"]
    assert [message["author"] for message in messages] == ["user", "assistant"]


def test_question_waits_for_the_summary_to_be_ready(client_api, client_user, runner):
    summary = Summary.objects.create(user=client_user, company_id="U_1", role="cfo")
    body = {"request_id": str(uuid.uuid4()), "message": "Что нового?"}

    response = client_api.post(f"/api/v1/summaries/{summary.pk}/messages/", body, format="json")

    assert response.status_code == 409


def test_finished_run_cannot_be_cancelled(runner, client_api, company_news):
    ready_summary(client_api)
    run = Run.objects.get()

    assert client_api.post(f"/api/v1/runs/{run.pk}/cancel/").status_code == 409


def test_bad_request_comes_back_as_an_error_event(runner, client_api):
    response = client_api.post(
        "/api/v1/summaries/", {"request_id": "nope"}, format="json", **STREAM
    )

    assert response.status_code == 400
    assert response.content.decode().startswith("id: 0\nevent: error\n")


def test_stalled_run_is_closed_with_an_error(client_api, client_user, runner, monkeypatch):
    monkeypatch.setattr("apps.summaries.api.streaming.PING_SECONDS", 0)
    monkeypatch.setattr("apps.summaries.api.streaming.POLL_SECONDS", 0)
    summary = Summary.objects.create(user=client_user, company_id="U_1", role="cfo")
    run = Run.objects.create(
        user=client_user, summary=summary, kind="summary", request_id=uuid.uuid4()
    )
    event = RunEvent.objects.create(run=run, seq=1, kind="started", data={})
    RunEvent.objects.filter(pk=event.pk).update(created_at=timezone.now() - timedelta(minutes=10))

    events = read_stream(client_api.get(f"/api/v1/runs/{run.pk}/events/", **STREAM))

    assert events[-1][0] == "error"
    run.refresh_from_db()
    assert run.status == Run.Status.FAILED


def test_run_waiting_in_queue_gets_half_an_hour_before_it_is_closed(client_user):
    summary = Summary.objects.create(user=client_user, company_id="U_1", role="cfo")
    run = Run.objects.create(
        user=client_user, summary=summary, kind="summary", request_id=uuid.uuid4()
    )
    waiting = RunEvent.objects.create(
        run=run, seq=1, kind="step", data={"id": "queue", "status": "running"}
    )

    RunEvent.objects.filter(pk=waiting.pk).update(created_at=timezone.now() - timedelta(minutes=10))
    assert close_if_abandoned(run.pk) is None

    RunEvent.objects.filter(pk=waiting.pk).update(created_at=timezone.now() - timedelta(minutes=31))
    assert close_if_abandoned(run.pk).kind == "error"


def test_cancelled_run_without_final_event_is_closed(client_api, client_user, runner, monkeypatch):
    monkeypatch.setattr("apps.summaries.api.streaming.PING_SECONDS", 0)
    monkeypatch.setattr("apps.summaries.api.streaming.POLL_SECONDS", 0)
    summary = Summary.objects.create(user=client_user, company_id="U_1", role="cfo")
    run = Run.objects.create(
        user=client_user,
        summary=summary,
        kind="summary",
        request_id=uuid.uuid4(),
        status=Run.Status.CANCELLED,
    )
    event = RunEvent.objects.create(run=run, seq=1, kind="started", data={})
    RunEvent.objects.filter(pk=event.pk).update(created_at=timezone.now() - timedelta(minutes=2))

    events = read_stream(client_api.get(f"/api/v1/runs/{run.pk}/events/", **STREAM))

    assert events[-1][0] == "cancelled"


def test_unanswered_questions_are_not_shown_in_history(runner, client_api, client_user):
    summary = Summary.objects.create(
        user=client_user, company_id="U_1", role="cfo", result={"events": [], "sources": []}
    )
    failed = Run.objects.create(
        user=client_user,
        summary=summary,
        kind="answer",
        request_id=uuid.uuid4(),
        status=Run.Status.FAILED,
    )
    Message.objects.create(summary=summary, run=failed, author="user", text="Что с ценами?")

    detail = client_api.get(f"/api/v1/summaries/{summary.pk}/").json()

    assert detail["messages"] == []


def test_anonymous_visitors_get_401(runner):
    assert APIClient().get("/api/v1/summaries/").status_code == 401


def test_two_accounts_of_same_company_have_separate_chats(
    client_api, client_user, django_user_model
):
    first = Summary.objects.create(user=client_user, company_id="U_1", role="cfo")
    Message.objects.create(summary=first, author="user", text="private-first-question")
    other_user = django_user_model.objects.create_user(username="same-company-other")
    ClientAccount.objects.create(
        user=other_user, company_id="U_1", company_title="Same", role=Role.CFO
    )
    second = Summary.objects.create(user=other_user, company_id="U_1", role="cfo")
    Message.objects.create(summary=second, author="user", text="private-second-question")
    other = APIClient()
    other.force_authenticate(other_user)
    for client, own, foreign, question in (
        (client_api, first, second, "private-first-question"),
        (other, second, first, "private-second-question"),
    ):
        assert [s["id"] for s in client.get("/api/v1/summaries/").json()] == [own.pk]
        detail = client.get(f"/api/v1/summaries/{own.pk}/").json()
        assert [m["text"] for m in detail["messages"]] == [question]
        assert client.get(f"/api/v1/summaries/{foreign.pk}/").status_code == 404
        assert (
            client.post(
                f"/api/v1/summaries/{foreign.pk}/messages/",
                {"request_id": str(uuid.uuid4()), "message": "foreign question"},
                format="json",
            ).status_code
            == 404
        )


def test_switching_cookie_session_does_not_reuse_previous_accounts_chat(django_user_model):
    client = APIClient()
    users, summaries = [], []
    for name in ("session-first", "session-second"):
        user = django_user_model.objects.create_user(
            username=name, password="session-test-password"
        )
        ClientAccount.objects.create(
            user=user, company_id="U_1", company_title="Same", role=Role.CFO
        )
        summary = Summary.objects.create(user=user, company_id="U_1", role="cfo")
        Message.objects.create(summary=summary, author="user", text=f"private-{name}")
        users.append(user)
        summaries.append(summary)
    for index in (0, 1, 0):
        response = client.post(
            "/api/v1/auth/login/",
            {"username": users[index].username, "password": "session-test-password"},
            format="json",
        )
        assert response.status_code == 200
        history = client.get("/api/v1/summaries/")
        assert [s["id"] for s in history.json()] == [summaries[index].pk]
        assert "no-store" in history["Cache-Control"]
        own = client.get(f"/api/v1/summaries/{summaries[index].pk}/")
        assert [m["text"] for m in own.json()["messages"]] == [f"private-{users[index].username}"]
        assert "no-store" in own["Cache-Control"]
        assert client.get(f"/api/v1/summaries/{summaries[1 - index].pk}/").status_code == 404

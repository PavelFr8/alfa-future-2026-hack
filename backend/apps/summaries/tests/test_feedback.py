import pytest
from rest_framework.test import APIClient

from apps.accounts.models import ClientAccount, Role
from apps.summaries.models import Feedback, Message, Summary

pytestmark = pytest.mark.django_db


@pytest.fixture
def summary(client_user):
    return Summary.objects.create(
        user=client_user, company_id="U_1", role="cfo", result={"events": [], "sources": []}
    )


def rate(client, summary_id, **body):
    return client.put(f"/api/v1/summaries/{summary_id}/feedback/", body, format="json")


def test_client_can_change_the_rating_of_a_summary(client_api, summary):
    first = rate(client_api, summary.pk, verdict="not_useful", reasons=["stale", "stale"])
    second = rate(client_api, summary.pk, verdict="useful", comment="  Пригодилось  ")

    assert first.json()["reasons"] == ["stale"]
    assert second.status_code == 200
    assert Feedback.objects.count() == 1
    detail = client_api.get(f"/api/v1/summaries/{summary.pk}/").json()
    # Причины нужны только к оценке «не помогло»: после «полезно» они не остаются.
    assert detail["feedback"] == [
        {"message_id": None, "verdict": "useful", "reasons": [], "comment": "Пригодилось"}
    ]


def test_answer_is_rated_separately_from_the_summary(client_api, summary):
    answer = Message.objects.create(summary=summary, author="assistant", text="Ставка выросла.")

    rate(client_api, summary.pk, verdict="useful")
    rate(
        client_api,
        summary.pk,
        message_id=str(answer.pk),
        verdict="not_useful",
        reasons=["wrong_facts"],
    )

    feedback = client_api.get(f"/api/v1/summaries/{summary.pk}/").json()["feedback"]
    assert {item["message_id"]: item["verdict"] for item in feedback} == {
        None: "useful",
        str(answer.pk): "not_useful",
    }


def test_only_own_summaries_and_answers_can_be_rated(client_api, summary, django_user_model):
    question = Message.objects.create(summary=summary, author="user", text="Что со ставкой?")
    stranger = django_user_model.objects.create_user(username="other", password="x" * 12)
    ClientAccount.objects.create(user=stranger, company_id="U_2", company_title="—", role=Role.CEO)
    other = APIClient()
    other.force_authenticate(stranger)

    assert rate(other, summary.pk, verdict="useful").status_code == 404
    assert (
        rate(client_api, summary.pk, message_id=str(question.pk), verdict="useful").status_code
        == 404
    )
    assert not Feedback.objects.exists()


def test_summary_that_is_not_ready_cannot_be_rated(client_api, client_user):
    running = Summary.objects.create(user=client_user, company_id="U_1", role="cfo")

    assert rate(client_api, running.pk, verdict="useful").status_code == 409


def test_unknown_verdict_or_reason_is_rejected(client_api, summary):
    assert rate(client_api, summary.pk, verdict="great").status_code == 400
    assert rate(client_api, summary.pk, verdict="not_useful", reasons=["boring"]).status_code == 400

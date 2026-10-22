import time
from unittest import mock

import pytest
from rest_framework.test import APIClient

from apps.accounts.authentication import issue_token
from apps.accounts.models import ClientAccount, Role

pytestmark = pytest.mark.django_db


@pytest.fixture
def client_user(django_user_model):
    user = django_user_model.objects.create_user(username="pharma", password="x" * 12)
    ClientAccount.objects.create(
        user=user, company_id="U_1", company_title="Фармацевтика", role=Role.CEO
    )
    return user


def with_token(token: str) -> APIClient:
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return client


def test_token_lets_the_bank_app_in_without_cookies(client_user):
    session = APIClient()
    session.force_authenticate(client_user)

    issued = session.post("/api/v1/auth/token/").json()

    assert issued["token_type"] == "Bearer"
    assert issued["expires_in"] == 3600
    me = with_token(issued["access_token"]).get("/api/v1/me/")
    assert me.json()["user"]["login"] == "pharma"


def test_expired_token_is_rejected(client_user):
    two_hours_ago = time.time() - 2 * 3600
    with mock.patch("django.core.signing.time.time", return_value=two_hours_ago):
        token = issue_token(client_user)

    response = with_token(token).get("/api/v1/me/")

    assert response.status_code == 401
    assert response.json() == {"detail": "Срок действия токена истёк."}


def test_forged_token_is_rejected(client_user):
    token = issue_token(client_user)

    response = with_token(token[:-4] + "abcd").get("/api/v1/me/")

    assert response.status_code == 401


def test_anonymous_request_gets_401_so_the_front_shows_login():
    response = APIClient().get("/api/v1/me/")

    assert response.status_code == 401
    assert response["WWW-Authenticate"] == "Bearer"

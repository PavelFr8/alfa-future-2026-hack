import pytest
from rest_framework.test import APIClient

from apps.accounts.models import ClientAccount, Role

pytestmark = pytest.mark.django_db

PASSWORD = "demo-password-2026"


@pytest.fixture
def client_user(django_user_model):
    user = django_user_model.objects.create_user(
        username="fashion", password=PASSWORD, first_name="Анна", last_name="Белова"
    )
    ClientAccount.objects.create(
        user=user, company_id="U_1", company_title="Оптовая торговля напитками", role=Role.CFO
    )
    return user


def browser() -> APIClient:
    """Клиент как браузер: CSRF проверяется, токен приходит в cookie от /auth/session/."""
    client = APIClient(enforce_csrf_checks=True)
    client.get("/api/v1/auth/session/")
    return client


def log_in(client: APIClient, username: str = "fashion", password: str = PASSWORD):
    return client.post(
        "/api/v1/auth/login/",
        {"username": username, "password": password},
        format="json",
        HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value,
    )


def test_session_says_who_is_anonymous_and_sets_csrf_cookie():
    response = APIClient().get("/api/v1/auth/session/")

    assert response.json() == {"authenticated": False, "account": None}
    assert "csrftoken" in response.cookies


def test_login_opens_session_with_company_and_role(client_user, sample_companies):
    client = browser()

    account = log_in(client).json()

    assert account["user"] == {"login": "fashion", "name": "Анна Белова"}
    assert account["role"] == {"id": "cfo", "title": "Финансовый директор"}
    assert account["company"]["title"] == "Оптовая торговля напитками"
    assert account["company"]["region"] == "Москва"
    assert client.get("/api/v1/auth/session/").json()["authenticated"] is True


def test_login_needs_csrf_token(client_user):
    client = browser()

    response = client.post(
        "/api/v1/auth/login/", {"username": "fashion", "password": PASSWORD}, format="json"
    )

    assert response.status_code == 403


def test_wrong_login_and_wrong_password_look_the_same(client_user):
    client = browser()

    wrong_password = log_in(client, password="not-the-password")
    unknown_user = log_in(client, username="nobody")

    assert wrong_password.status_code == unknown_user.status_code == 400
    assert wrong_password.json() == unknown_user.json() == {"detail": "Неверный логин или пароль."}


def test_user_without_company_cannot_log_in(django_user_model):
    django_user_model.objects.create_user(username="analyst", password=PASSWORD)

    response = log_in(browser(), username="analyst")

    assert response.status_code == 403


def test_logout_closes_session(client_user):
    client = browser()
    log_in(client)

    response = client.post(
        "/api/v1/auth/logout/", HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value
    )

    assert response.status_code == 204
    assert client.get("/api/v1/me/").status_code == 401


def test_login_attempts_are_rate_limited(client_user):
    client = browser()

    statuses = [log_in(client, password="guess").status_code for _ in range(11)]

    assert statuses[-1] == 429

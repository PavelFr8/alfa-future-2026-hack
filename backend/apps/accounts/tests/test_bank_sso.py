import secrets
from datetime import timedelta

import jwt
import pytest
from django.utils import timezone

from apps.accounts.bank_sso import AUDIENCE, ISSUER
from apps.accounts.models import BankLogin, ClientAccount, Role

pytestmark = pytest.mark.django_db
SECRET = "test-bank-sso-secret-" + "x" * 20


@pytest.fixture(autouse=True)
def sso(settings):
    settings.BANK_SSO_SECRET = SECRET
    settings.BANK_DEMO_ENABLED = True
    settings.PUBLIC_URL = ""


def link(*, secret=SECRET, lifetime=timedelta(minutes=5), issued=None, **claims) -> str:
    issued = issued or timezone.now()
    payload = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": "bank-client-42",
        "iat": issued,
        "exp": issued + lifetime,
        "jti": secrets.token_urlsafe(8),
        "company_id": "U_1",
        "role": "cfo",
        "name": "Анна Белова",
        **claims,
    }
    return jwt.encode(payload, secret, algorithm="HS256")


def enter(client, token):
    return client.get("/sso/bank/", {"token": token})


def session(client) -> dict:
    return client.get("/api/v1/auth/session/").json()


def test_signed_link_lets_the_client_in_without_a_password(client, sample_companies):
    response = enter(client, link())

    assert response.status_code == 302
    assert response["Location"] == "/app/"
    account = ClientAccount.objects.get(user__username="bank-client-42")
    assert (account.company_id, account.role) == ("U_1", Role.CFO)
    assert account.company_title == "Торговля оптовая напитками"
    assert account.user.get_full_name() == "Анна Белова"
    assert not account.user.has_usable_password()
    assert BankLogin.objects.get().user == account.user
    assert session(client)["authenticated"] is True


def test_a_link_works_only_once(client, sample_companies):
    token = link()
    enter(client, token)
    client.logout()

    response = enter(client, token)

    assert response.status_code == 403
    assert "уже входили" in response.content.decode()
    assert BankLogin.objects.count() == 1


@pytest.mark.parametrize(
    ("token", "reason"),
    [
        (lambda: link(issued=timezone.now() - timedelta(hours=1)), "устарела"),
        (lambda: link(secret="another-secret-" + "y" * 30), "подписана не банком"),
        (lambda: link(lifetime=timedelta(hours=8)), "дольше чем на пять минут"),
        (lambda: link(role="owner"), "неизвестная роль"),
        (lambda: link(company_id="U_404"), "U_404"),
        (lambda: "not-a-token", "подписана не банком"),
    ],
)
def test_a_bad_link_does_not_let_anyone_in(client, sample_companies, token, reason):
    response = enter(client, token())

    assert response.status_code == 403
    assert reason in response.content.decode()
    assert not ClientAccount.objects.exists()
    assert session(client)["authenticated"] is False


def test_a_link_cannot_open_a_bank_employee_account(client, sample_companies, django_user_model):
    django_user_model.objects.create_user(username="bank-client-42", is_staff=True)

    response = enter(client, link())

    assert response.status_code == 403
    assert not ClientAccount.objects.exists()


def test_the_bank_owns_company_and_role_of_a_returning_client(client, sample_companies):
    enter(client, link())

    enter(client, link(company_id="U_3", role="ceo", company_title="Разработчик ПО"))

    account = ClientAccount.objects.get(user__username="bank-client-42")
    assert (account.company_id, account.role, account.company_title) == (
        "U_3",
        Role.CEO,
        "Разработчик ПО",
    )


def test_entry_is_off_without_a_shared_secret(client, settings, sample_companies):
    settings.BANK_SSO_SECRET = ""

    assert enter(client, link()).status_code == 404


@pytest.fixture
def demo_client(django_user_model):
    user = django_user_model.objects.create_user(username="drinks", first_name="Анна")
    return ClientAccount.objects.create(
        user=user, company_id="U_1", company_title="Оптовик напитков", role=Role.CFO, is_demo=True
    )


def test_demo_bank_opens_the_module_for_the_chosen_demo_client(
    client, sample_companies, demo_client
):
    page = client.get("/sso/demo-bank/").content.decode()

    response = client.post("/sso/demo-bank/", {"client": "drinks"}, follow=True)

    assert "Оптовик напитков" in page
    assert response.redirect_chain[-1] == ("/app/", 302)
    assert session(client)["account"]["user"]["login"] == "drinks"
    assert BankLogin.objects.get().issued_by == "демо-банк стенда"


def test_demo_bank_signs_links_only_for_demo_clients(client, sample_companies, demo_client):
    ClientAccount.objects.filter(pk=demo_client.pk).update(is_demo=False)

    assert client.post("/sso/demo-bank/", {"client": "drinks"}).status_code == 404


def test_without_demo_bank_the_landing_button_leads_to_password_login(client, settings):
    settings.BANK_DEMO_ENABLED = False

    response = client.get("/sso/demo-bank/")

    assert (response.status_code, response["Location"]) == (302, "/app/")

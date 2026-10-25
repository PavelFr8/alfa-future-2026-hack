import uuid
from io import StringIO
from urllib.parse import parse_qs, urlparse

import jwt
import pytest
from django.contrib.auth import authenticate
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client

from apps.accounts.bank_sso import AUDIENCE
from apps.accounts.models import ClientAccount, Role
from apps.accounts.staff import EXPERT_GROUP, save_expert
from apps.summaries.container import use_runner
from apps.summaries.models import Run, Summary

pytestmark = pytest.mark.django_db
SECRET = "test-bank-sso-secret-" + "x" * 20
ADD_URL = "/admin/accounts/clientaccount/add/"


@pytest.fixture
def expert():
    return save_expert("jury", "jury-password-2026")


@pytest.fixture
def staff_client(expert):
    client = Client()
    client.force_login(expert)
    return client


def new_client_form(**fields) -> dict:
    return {
        "login": "ivanov",
        "password": "ivanov-cfo-2026",
        "first_name": "Иван",
        "last_name": "Иванов",
        "company_id": "U_1",
        "company_title": "",
        "role": "cfo",
        **fields,
    }


def test_expert_creates_a_client_for_any_company_in_the_browser(staff_client, sample_companies):
    assert 'name="login"' in staff_client.get(ADD_URL).content.decode()

    response = staff_client.post(ADD_URL, new_client_form())

    account = ClientAccount.objects.get(user__username="ivanov")
    assert response.status_code == 302
    assert response["Location"] == f"/admin/accounts/clientaccount/{account.pk}/change/"
    assert account.company_title == "Торговля оптовая напитками"
    assert (account.role, account.is_demo) == (Role.CFO, False)
    assert authenticate(username="ivanov", password="ivanov-cfo-2026") is not None


def test_company_list_opens_the_client_form_with_this_company(staff_client, sample_companies):
    companies = staff_client.get("/admin/companies/company/").content.decode()

    form = staff_client.get(ADD_URL, {"company_id": "U_3"}).content.decode()

    assert f"{ADD_URL}?company_id=U_1&amp;company_title=" in companies
    assert 'value="U_3"' in form


@pytest.mark.parametrize(
    ("fields", "error"),
    [
        ({"company_id": "U_404"}, "Компании U_404 нет"),
        ({"login": "jury"}, "Этот логин уже занят"),
        ({"password": "12345678"}, "слишком"),
    ],
)
def test_client_form_explains_what_is_wrong(staff_client, sample_companies, fields, error):
    response = staff_client.post(ADD_URL, new_client_form(**fields))

    assert response.status_code == 200
    assert error in response.content.decode()
    assert not ClientAccount.objects.exists()


def test_open_module_signs_a_one_time_bank_link_for_this_client(
    staff_client, settings, sample_companies
):
    settings.BANK_SSO_SECRET = SECRET
    settings.PUBLIC_URL = "https://alfa-news.example"
    staff_client.post(ADD_URL, new_client_form())
    account = ClientAccount.objects.get()
    url = f"/admin/accounts/clientaccount/{account.pk}/open/"

    page = staff_client.get(f"/admin/accounts/clientaccount/{account.pk}/change/")
    response = staff_client.post(url)

    assert "Открыть модуль как клиент" in page.content.decode()
    target = urlparse(response["Location"])
    assert (target.scheme, target.netloc, target.path) == (
        "https",
        "alfa-news.example",
        "/sso/bank/",
    )
    token = parse_qs(target.query)["token"][0]
    claims = jwt.decode(token, SECRET, algorithms=["HS256"], audience=AUDIENCE)
    assert (claims["sub"], claims["company_id"], claims["act"]) == (
        "ivanov",
        "U_1",
        {"sub": "jury"},
    )
    # По GET ссылку не выдаём: её мог бы подставить чужой сайт.
    assert "token" not in staff_client.get(url)["Location"]


class RecordingRunner:
    def __init__(self):
        self.started = []

    def start_summary(self, user, request_id):
        self.started.append(user.username)


@pytest.fixture
def runner():
    recording = RecordingRunner()
    use_runner(recording)
    yield recording
    use_runner(None)


def demo_accounts(django_user_model, count: int) -> list[ClientAccount]:
    return [
        ClientAccount.objects.create(
            user=django_user_model.objects.create_user(username=f"demo-{index}"),
            company_id="U_1",
            company_title="Оптовик",
            role=Role.CEO,
            is_demo=True,
        )
        for index in range(count)
    ]


def prepare(staff_client, accounts):
    return staff_client.post(
        "/admin/accounts/clientaccount/",
        {"action": "prepare_summaries", "_selected_action": [a.pk for a in accounts]},
        follow=True,
    )


def test_expert_prepares_summaries_and_skips_clients_already_waiting(
    staff_client, runner, django_user_model
):
    accounts = demo_accounts(django_user_model, 3)
    busy = accounts[0].user
    summary = Summary.objects.create(user=busy, company_id="U_1", role="ceo")
    Run.objects.create(user=busy, summary=summary, kind=Run.Kind.SUMMARY, request_id=uuid.uuid4())

    page = prepare(staff_client, accounts).content.decode()

    assert sorted(runner.started) == ["demo-1", "demo-2"]
    assert "Сводки готовятся: 2" in page
    assert "их пропустили" in page


def test_too_many_summaries_at_once_are_refused(staff_client, runner, django_user_model):
    page = prepare(staff_client, demo_accounts(django_user_model, 7)).content.decode()

    assert runner.started == []
    assert "Не больше 6 клиентов за раз" in page


def test_expert_sees_everything_but_cannot_delete(staff_client, expert, sample_companies):
    staff_client.post(ADD_URL, new_client_form())
    account = ClientAccount.objects.get()

    assert staff_client.get("/admin/summaries/summary/").status_code == 200
    assert staff_client.get("/admin/news/toolcall/").status_code == 200
    assert staff_client.get("/admin/accounts/banklogin/").status_code == 200
    assert (
        staff_client.get(f"/admin/accounts/clientaccount/{account.pk}/delete/").status_code == 403
    )
    assert staff_client.get("/admin/auth/user/").status_code == 403
    assert not expert.is_superuser
    assert not any(p.startswith(("accounts.delete", "auth.")) for p in expert.get_all_permissions())


def run_create_jury() -> str:
    out = StringIO()
    call_command("create_jury", stdout=out)
    return out.getvalue()


def test_create_jury_does_nothing_without_password(settings, django_user_model):
    settings.JURY_PASSWORD = ""

    assert "не задан" in run_create_jury()
    assert not django_user_model.objects.exists()


def test_create_jury_makes_an_expert_and_updates_the_password(settings):
    settings.JURY_LOGIN, settings.JURY_PASSWORD = "jury", "first-password-2026"
    run_create_jury()
    settings.JURY_PASSWORD = "second-password-2026"

    output = run_create_jury()

    user = authenticate(username="jury", password="second-password-2026")
    assert user is not None and user.is_staff
    assert EXPERT_GROUP in output
    assert list(user.groups.values_list("name", flat=True)) == [EXPERT_GROUP]


def test_create_jury_refuses_a_client_login(settings, django_user_model):
    user = django_user_model.objects.create_user(username="pharma")
    ClientAccount.objects.create(user=user, company_id="U_1", company_title="x", role=Role.CEO)
    settings.JURY_LOGIN, settings.JURY_PASSWORD = "pharma", "jury-password-2026"

    with pytest.raises(CommandError, match="клиенту"):
        run_create_jury()

    assert not django_user_model.objects.get(username="pharma").is_staff

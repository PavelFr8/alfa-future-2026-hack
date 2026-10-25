import pytest
from django.test import Client

from apps.accounts.models import ClientAccount, Role
from apps.accounts.staff import save_expert

pytestmark = pytest.mark.django_db


@pytest.fixture
def staff_client():
    client = Client()
    client.force_login(save_expert("jury", "jury-password-2026"))
    return client


def test_login_page_is_the_branded_cabinet(client):
    page = client.get("/admin/login/").content.decode()

    assert "cabinet/cabinet.css" in page
    assert "кабинет сотрудника" in page
    assert "Администрирование Django" not in page


def test_home_leads_to_every_part_of_the_cabinet(staff_client, settings, django_user_model):
    settings.PUBLIC_URL = "https://alfa-news.example"
    user = django_user_model.objects.create_user(username="pharma")
    ClientAccount.objects.create(user=user, company_id="U_1", company_title="x", role=Role.CEO)

    page = staff_client.get("/admin/").content.decode()

    assert 'href="/admin/case/"' in page
    assert 'href="/admin/monitoring/"' in page
    assert 'href="/admin/accounts/clientaccount/"' in page
    assert 'href="https://alfa-news.example/sso/demo-bank/"' in page
    assert "<dt>Клиентов</dt><dd>1</dd>" in page
    assert "recent-actions-module" not in page


def test_every_admin_page_wears_the_cabinet_theme(staff_client):
    for url in ("/admin/accounts/clientaccount/", "/admin/monitoring/", "/admin/case/"):
        assert "cabinet/cabinet.css" in staff_client.get(url).content.decode(), url

import pytest
from django.test import Client

from apps.accounts.models import ClientAccount, Role
from apps.accounts.staff import save_expert
from apps.quality.tests.factories import expert_report, summary_with_run

pytestmark = pytest.mark.django_db
URL = "/admin/case/"


@pytest.fixture
def jury_client():
    client = Client()
    client.force_login(save_expert("jury", "jury-password-2026"))
    return client


@pytest.fixture
def ready_summary(django_user_model):
    user = django_user_model.objects.create_user(username="pharma")
    ClientAccount.objects.create(
        user=user, company_id="U_1", company_title="Фармпроизводство", role=Role.CEO, is_demo=True
    )
    return summary_with_run(user, "U_1", expert_report("c1", "macro:key_rate"))


def test_case_page_is_only_for_bank_staff(client):
    assert client.get(URL).status_code == 302


def test_case_page_walks_the_jury_through_every_criterion(jury_client, settings, ready_summary):
    settings.BANK_SSO_SECRET = "test-bank-sso-secret-" + "x" * 20
    settings.PUBLIC_URL = "https://alfa-news.example"

    page = jury_client.get(URL).content.decode()

    assert page.count('class="case-number"') == 12
    assert "Трассируемость" in page
    assert 'href="https://alfa-news.example/sso/demo-bank/" target="_blank"' in page
    assert f"/admin/monitoring/summaries/{ready_summary.pk}/" in page
    assert "Открыть как клиент" in page
    assert "завершит сессию в админке" not in page
    assert "/admin/case/" in jury_client.get("/admin/").content.decode()


def test_case_page_warns_when_module_and_admin_share_one_address(jury_client, settings):
    settings.PUBLIC_URL = ""

    page = jury_client.get(URL).content.decode()

    assert "завершит сессию в админке" in page
    assert "Сводок пока нет" in page

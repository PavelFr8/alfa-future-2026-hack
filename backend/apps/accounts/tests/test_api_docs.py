import pytest
from rest_framework.test import APIClient

from apps.accounts.models import ClientAccount, Role

pytestmark = pytest.mark.django_db

DOCS = ["/api/docs/", "/api/schema/"]


@pytest.mark.parametrize("url", DOCS)
def test_docs_ask_anonymous_visitors_to_log_in(url):
    response = APIClient().get(url)

    assert response.status_code == 401
    assert response["WWW-Authenticate"].startswith("Basic")


@pytest.mark.parametrize("url", DOCS)
def test_docs_are_closed_to_bank_clients(url, django_user_model):
    user = django_user_model.objects.create_user(username="fashion", password="x" * 12)
    ClientAccount.objects.create(user=user, company_id="U_1", company_title="—", role=Role.CFO)
    client = APIClient()
    client.force_authenticate(user)

    assert client.get(url).status_code == 403


@pytest.mark.parametrize("url", DOCS)
def test_docs_are_open_to_staff(url, admin_client):
    assert admin_client.get(url).status_code == 200

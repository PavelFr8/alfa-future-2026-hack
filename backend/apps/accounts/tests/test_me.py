import pytest
from rest_framework.test import APIClient

from apps.accounts.models import ClientAccount, Role

pytestmark = pytest.mark.django_db


@pytest.fixture
def client_api(django_user_model):
    user = django_user_model.objects.create_user(username="drinks", password="x" * 12)
    ClientAccount.objects.create(
        user=user, company_id="U_1", company_title="Оптовая торговля напитками", role=Role.CFO
    )
    client = APIClient()
    client.force_authenticate(user)
    return client


def test_me_describes_company_from_dataset(client_api, sample_companies):
    company = client_api.get("/api/v1/me/").json()["company"]

    assert company == {
        "id": "U_1",
        "title": "Оптовая торговля напитками",
        "industry": "Торговля оптовая напитками",
        "okved_code": "46.34",
        "region": "Москва",
        "city": "г. Москва",
        "scale": {
            "group_revenue": 44_400_000_000,
            "group_members": 1,
            "group_is_large": True,
            "revenue": 44_400_000_000,
            "share_of_group": 1.0,
        },
        # В тестовых данных пять компаний: для места в отрасли их слишком мало.
        "position": None,
        "loaded": True,
    }


def test_me_works_before_companies_are_imported(client_api):
    company = client_api.get("/api/v1/me/").json()["company"]

    assert company["loaded"] is False
    assert company["title"] == "Оптовая торговля напитками"


def test_user_without_company_is_not_a_client(api_client):
    response = api_client.get("/api/v1/me/")

    assert response.status_code == 403


def test_topics_explain_why_each_one_matters(client_api, sample_companies, news):
    topics = {topic["id"]: topic for topic in client_api.get("/api/v1/me/topics/").json()}

    assert topics["industry:wholesale_food"]["reasons"] == [
        "Основной вид деятельности, ОКВЭД 46.34"
    ]
    assert topics["trade:gruziya"]["reasons"] == ["Внешняя торговля: Грузия"]
    assert "Есть кредит" in topics["macro:key_rate"]["reasons"]
    assert topics["macro:key_rate"]["freshness"] == "missing"


def test_topics_wait_until_company_is_imported(client_api, news):
    response = client_api.get("/api/v1/me/topics/")

    assert response.status_code == 409

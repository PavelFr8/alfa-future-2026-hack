import pytest

pytestmark = pytest.mark.django_db


def ids(response) -> list[str]:
    return [company["id"] for company in response.json()["results"]]


def test_companies_require_authentication(client, sample_companies):
    response = client.get("/api/v1/companies/")

    assert response.status_code in (401, 403)


def test_list_puts_largest_companies_first(api_client, sample_companies):
    response = api_client.get("/api/v1/companies/")

    assert response.status_code == 200
    assert response.json()["count"] == 5
    assert ids(response) == ["U_1", "U_4", "U_2", "U_3", "U_5"]
    assert response.json()["results"][0]["is_large"] is True


def test_list_can_show_only_large_companies(api_client, sample_companies):
    response = api_client.get("/api/v1/companies/", {"large_only": "true"})

    assert ids(response) == ["U_1", "U_4"]


def test_list_searches_by_activity_name_and_id(api_client, sample_companies):
    assert ids(api_client.get("/api/v1/companies/", {"q": "напитк"})) == ["U_1"]
    assert ids(api_client.get("/api/v1/companies/", {"q": "U_3"})) == ["U_3"]


def test_company_detail_shows_products_and_counterparties(api_client, sample_companies):
    response = api_client.get("/api/v1/companies/U_1/")

    assert response.status_code == 200
    company = response.json()
    assert company["products"]["credit"] is True
    assert company["products"]["salary_project"] is True
    assert company["trade_countries"] == ["ГРУЗИЯ", "АЗЕРБАЙДЖАН"]
    largest_supplier = next(cp for cp in company["counterparties"] if cp["role"] == "supplier")
    assert largest_supplier == {
        "counterparty_id": "U_4",
        "role": "supplier",
        "amount": 9_000_000,
        "payments": 20,
        "okved_code": "49.41.2",
        "okved_name": "Перевозка грузов неспециализированными автотранспортными средствами",
    }


def test_unknown_company_returns_404(api_client, sample_companies):
    response = api_client.get("/api/v1/companies/U_404/")

    assert response.status_code == 404

import pytest
from rest_framework.test import APIClient
from rest_framework.throttling import ScopedRateThrottle

from apps.news.models import Article, ToolCall

from .fakes import raw_article

pytestmark = pytest.mark.django_db

SEARCH_URL = "/api/v1/news/search/"


@pytest.fixture
def key_rate_news(source):
    source.articles["ключевая ставка ЦБ"] = [raw_article("ЦБ сохранил ключевую ставку 14%")]


@pytest.fixture
def admin_api_client(django_user_model):
    admin = django_user_model.objects.create_superuser(username="admin", password="admin-pass")
    client = APIClient()
    client.force_authenticate(admin)
    return client


def test_search_requires_authentication(client, news):
    response = client.post(SEARCH_URL, {"topics": ["macro:key_rate"]}, "application/json")

    assert response.status_code in (401, 403)


def test_company_search_returns_documented_contract(
    api_client, news, key_rate_news, sample_companies
):
    response = api_client.post(SEARCH_URL, {"company_id": "U_1"}, format="json")

    assert response.status_code == 200
    body = response.json()
    assert body["schema_version"] == "0.1"
    assert body["company_id"] == "U_1"
    assert body["window"] == {"date_from": "2026-09-21", "date_to": "2026-10-21"}
    assert body["partial"] is False
    key_rate = next(topic for topic in body["topics"] if topic["id"] == "macro:key_rate")
    assert key_rate["matched_by"] == ["CL_PRODUCT_LOA_MARK=1"]
    article = body["articles"][0]
    assert article["title"] == "ЦБ сохранил ключевую ставку 14%"
    assert article["source"] == {"name": "Интерфакс", "domain": "interfax.ru"}
    assert article["relevance"]["matched_by"] == ["CL_PRODUCT_LOA_MARK=1"]
    assert article["provenance"] == "external_news"
    assert article["text"] is None


def test_search_needs_company_topics_or_keywords(api_client, news):
    response = api_client.post(SEARCH_URL, {}, format="json")

    assert response.status_code == 400


def test_search_refuses_dates_older_than_parser_window(api_client, news):
    response = api_client.post(
        SEARCH_URL, {"topics": ["macro:key_rate"], "date_from": "2026-08-01"}, format="json"
    )

    assert response.status_code == 400
    assert "30 дней" in response.json()["date_from"][0]


def test_search_reports_unknown_company_and_topic(api_client, news):
    unknown_company = api_client.post(SEARCH_URL, {"company_id": "U_404"}, format="json")
    unknown_topic = api_client.post(SEARCH_URL, {"topics": ["trade:atlantida"]}, format="json")

    assert unknown_company.status_code == 404
    assert unknown_topic.status_code == 400


def test_caller_from_header_goes_to_call_log(api_client, news, key_rate_news):
    api_client.post(
        SEARCH_URL, {"topics": ["macro:key_rate"]}, format="json", HTTP_X_CALLER="agent"
    )

    assert ToolCall.objects.get().caller == "agent:analyst"


def test_article_detail_shows_text_and_topics(api_client, news, key_rate_news):
    found = api_client.post(SEARCH_URL, {"topics": ["macro:key_rate"]}, format="json").json()
    article_id = found["articles"][0]["id"]
    Article.objects.filter(pk=article_id).update(
        url="https://www.interfax.ru/1", text="Полный текст", enrich_status="done"
    )

    response = api_client.get(f"/api/v1/news/articles/{article_id}/")

    assert response.status_code == 200
    article = response.json()
    assert article["text"] == "Полный текст"
    assert article["url"] == "https://www.interfax.ru/1"
    assert article["topics"] == ["macro:key_rate"]
    assert article["provenance"] == "external_news"


def test_unknown_article_returns_404(api_client, news):
    assert api_client.get("/api/v1/news/articles/art_missing/").status_code == 404


def test_company_topics_explain_why_each_topic_was_chosen(api_client, news, sample_companies):
    response = api_client.get("/api/v1/news/companies/U_1/topics/")

    assert response.status_code == 200
    topics = {topic["id"]: topic for topic in response.json()}
    assert topics["trade:gruziya"]["matched_by"] == ["FTS_COUNTRY_NAME=ГРУЗИЯ"]
    assert topics["trade:gruziya"]["freshness"] == "missing"
    assert api_client.get("/api/v1/news/companies/U_404/topics/").status_code == 404


def test_topic_list_shows_cache_state(api_client, news, key_rate_news):
    api_client.post(SEARCH_URL, {"topics": ["macro:key_rate"]}, format="json")

    response = api_client.get("/api/v1/news/topics/")

    assert response.status_code == 200
    [topic] = response.json()
    assert topic["id"] == "macro:key_rate"
    assert topic["article_count"] == 1
    assert topic["freshness"] == "fresh"


def test_only_admin_can_start_warmup(api_client, admin_api_client, news, source):
    assert api_client.post("/api/v1/news/warmup/").status_code == 403

    response = admin_api_client.post("/api/v1/news/warmup/")

    assert response.status_code == 202
    assert "macro:key_rate" in response.json()["topics"]
    assert source.calls


def test_search_is_rate_limited_per_user(api_client, news, monkeypatch):
    monkeypatch.setitem(ScopedRateThrottle.THROTTLE_RATES, "news_search", "2/min")
    request = {"topics": ["macro:key_rate"]}

    statuses = [api_client.post(SEARCH_URL, request, format="json").status_code for _ in range(3)]

    assert statuses == [200, 200, 429]


def test_status_is_available_only_to_admin(api_client, admin_api_client, news):
    assert api_client.get("/api/v1/news/status/").status_code == 403

    response = admin_api_client.get("/api/v1/news/status/")

    assert response.status_code == 200
    assert response.json()["using_backup_source"] is False
    assert response.json()["topics_total"] == 0

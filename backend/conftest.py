from pathlib import Path

import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from apps.companies.services import import_dataset

SAMPLE_DATA = Path(__file__).parent / "apps" / "companies" / "tests" / "fixtures"


@pytest.fixture
def sample_companies(db):
    return import_dataset(
        SAMPLE_DATA / "companies_sample.csv", SAMPLE_DATA / "payments_sample.csv", top_n=3
    )


@pytest.fixture
def api_client(django_user_model):
    user = django_user_model.objects.create_user(username="analyst", password="analyst-pass")
    client = APIClient()
    client.force_authenticate(user)
    return client


@pytest.fixture(autouse=True)
def empty_cache():
    # Счётчики лимита запросов живут в кэше — каждый тест начинает с чистого листа.
    cache.clear()

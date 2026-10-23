from pathlib import Path

import pytest
from django.core.cache import caches
from rest_framework.test import APIClient

from apps.companies.services import import_dataset
from apps.news import container
from apps.news.config import ParserSettings
from apps.news.tests.fakes import FakeClock, FakeFetcher, FakeNewsSource, InlineExecutor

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
    # Счётчики лимита запросов и ответы модели живут в кэше — каждый тест начинает с чистого листа.
    for backend in caches.all():
        backend.clear()


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def source():
    return FakeNewsSource()


@pytest.fixture
def fetcher():
    return FakeFetcher()


@pytest.fixture
def news(db, clock, source, fetcher):
    """Парсер на фейковых источниках. Его же получают API, сводки и команды manage.py."""
    parser = container.build_parser(
        source=source,
        fetcher=fetcher,
        clock=clock,
        settings=ParserSettings(),
        executor=InlineExecutor(),
    )
    container.use_parser(parser)
    yield parser
    container.use_parser(None)

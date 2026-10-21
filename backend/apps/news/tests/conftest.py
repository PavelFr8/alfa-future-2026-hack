import pytest

from apps.news import container
from apps.news.config import ParserSettings

from .fakes import FakeClock, FakeFetcher, FakeNewsSource, InlineExecutor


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
    """Парсер на фейковых источниках. Его же получают API и команды manage.py."""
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

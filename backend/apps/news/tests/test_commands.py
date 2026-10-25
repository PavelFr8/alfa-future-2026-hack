import shutil
from datetime import timedelta
from io import StringIO
from pathlib import Path

import pytest
from django.core.management import call_command

from apps.companies.importer import COMPANIES_FILE, PAYMENTS_FILE
from apps.companies.models import Company
from apps.news import container
from apps.news.application.ports import FetchedArticle
from apps.news.config import ParserSettings
from apps.news.domain.articles import EnrichStatus
from apps.news.models import Article, ToolCall, Topic

from .fakes import NOW, InlineExecutor, raw_article

COMPANY_FIXTURES = Path(__file__).parents[2] / "companies" / "tests" / "fixtures"

# Worker сам закрывает старые соединения: тесту нужен настоящий жизненный цикл транзакций.
pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def data_dir(tmp_path, settings):
    raw = tmp_path / "raw"
    raw.mkdir()
    shutil.copy(COMPANY_FIXTURES / "companies_sample.csv", raw / COMPANIES_FILE)
    shutil.copy(COMPANY_FIXTURES / "payments_sample.csv", raw / PAYMENTS_FILE)
    settings.DATA_DIR = tmp_path
    return tmp_path


def run(command: str, **options) -> str:
    output = StringIO()
    call_command(command, stdout=output, stderr=output, **options)
    return output.getvalue()


def test_worker_imports_companies_and_downloads_queued_texts(news, fetcher, data_dir):
    Article.objects.create(
        id="art_1",
        source_link="https://news.example/1",
        title="ЦБ сохранил ключевую ставку 14%",
        published_at=NOW,
        fetched_at=NOW,
        cluster_id="evt_1",
        enrich_priority=1,
    )
    fetcher.pages["https://news.example/1"] = FetchedArticle("https://www.interfax.ru/1", "Текст.")

    run("news_worker", once=True)

    assert Company.objects.count() == 5
    assert Article.objects.get().enrich_status == EnrichStatus.DONE


def test_worker_warms_up_cache_when_enabled(db, clock, source, fetcher, data_dir):
    source.articles["ключевая ставка ЦБ"] = [raw_article("ЦБ сохранил ключевую ставку 14%")]
    parser = container.build_parser(
        source=source,
        fetcher=fetcher,
        clock=clock,
        settings=ParserSettings(warmup_enabled=True),
        executor=InlineExecutor(),
    )
    container.use_parser(parser)
    try:
        run("news_worker", once=True)
    finally:
        container.use_parser(None)

    assert Topic.objects.get(pk="macro:key_rate").fetched_at == clock.now()


def test_warmup_command_reports_loaded_topics_and_a_summary(news, source, sample_companies):
    source.articles["ключевая ставка ЦБ"] = [raw_article("ЦБ сохранил ключевую ставку 14%")]

    output = run("news_warmup")

    assert "macro:key_rate: refreshed, новых статей 1" in output
    assert "trade:azerbaydzhan" in output
    assert "Готово: тем" in output


def test_worker_leaves_heartbeat_and_cleans_old_data(news, data_dir, tmp_path, monkeypatch):
    heartbeat = tmp_path / "heartbeat"
    monkeypatch.setattr("apps.news.management.commands.news_worker.HEARTBEAT_FILE", heartbeat)
    ToolCall.objects.create(caller="agent", tool="search_news")
    ToolCall.objects.update(created_at=NOW - timedelta(days=60))

    run("news_worker", once=True)

    assert heartbeat.exists()
    assert ToolCall.objects.count() == 0


def test_cleanup_command_reports_what_was_removed(news):
    output = run("news_cleanup")

    assert "Удалено статей: 0" in output

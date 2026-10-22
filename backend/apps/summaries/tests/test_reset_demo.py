import uuid
from io import StringIO

import pytest
from django.core.management import call_command

from apps.accounts.models import ClientAccount
from apps.news.models import Article, Topic
from apps.summaries.application.runs import snapshot
from apps.summaries.models import Run, Summary

pytestmark = pytest.mark.django_db


def news_step(run: Run) -> dict:
    return next(step for step in snapshot(run)["steps"] if step["id"] == "news")


def test_reset_forgets_news_and_summaries_but_keeps_clients(runner, client_user, company_news):
    runner.start_summary(client_user, uuid.uuid4())
    assert Article.objects.exists()

    call_command("reset_demo", yes=True, stdout=StringIO())

    assert not Article.objects.exists()
    assert not Topic.objects.filter(fetched_at__isnull=False).exists()
    assert not Summary.objects.exists()
    assert not Run.objects.exists()
    assert ClientAccount.objects.filter(user=client_user).exists()


def test_after_reset_news_are_searched_again_not_taken_from_cache(
    runner, client_user, company_news
):
    runner.start_summary(client_user, uuid.uuid4())
    cached = runner.start_summary(client_user, uuid.uuid4())
    assert "из кэша" in news_step(cached)["detail"]

    call_command("reset_demo", yes=True, stdout=StringIO())
    fresh = runner.start_summary(client_user, uuid.uuid4())
    fresh.refresh_from_db()

    assert "из кэша" not in news_step(fresh)["detail"]
    assert fresh.status == Run.Status.DONE


def test_without_confirmation_nothing_is_deleted(runner, client_user, company_news, monkeypatch):
    runner.start_summary(client_user, uuid.uuid4())
    monkeypatch.setattr("builtins.input", lambda prompt: "n")

    call_command("reset_demo", stdout=StringIO())

    assert Article.objects.exists()
    assert Summary.objects.exists()

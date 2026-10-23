import pytest
from rest_framework.test import APIClient

from apps.accounts.models import ClientAccount, Role
from apps.companies.services import get_profile
from apps.news.application.ports import FetchedArticle
from apps.news.domain.catalog import derive_topics
from apps.news.tests.fakes import InlineExecutor, raw_article
from apps.summaries.application.runs import RunQueue
from apps.summaries.container import build_runner, use_runner
from apps.summaries.infrastructure.draft_agent import DraftAgent


def inline_queue() -> RunQueue:
    return RunQueue(InlineExecutor(), slots=1, announcer=InlineExecutor())


@pytest.fixture
def runner(news):
    """Сервис сводок на фейковом парсере: работа выполняется сразу, внутри запроса."""
    service = build_runner(
        parser=news,
        agent=DraftAgent(),
        summary_queue=inline_queue(),
        answer_queue=inline_queue(),
        step_executor=InlineExecutor(),
    )
    use_runner(service)
    yield service
    use_runner(None)


@pytest.fixture
def client_user(django_user_model, sample_companies):
    user = django_user_model.objects.create_user(
        username="drinks", password="x" * 12, first_name="Анна", last_name="Белова"
    )
    ClientAccount.objects.create(
        user=user, company_id="U_1", company_title="Оптовая торговля напитками", role=Role.CFO
    )
    return user


@pytest.fixture
def client_api(client_user):
    client = APIClient()
    client.force_authenticate(client_user)
    return client


def topic_queries(company_id: str) -> dict[str, str]:
    """Первый запрос каждой темы компании: по нему фейковый источник отдаёт статьи."""
    profile = get_profile(company_id)
    return {match.spec.id: match.spec.queries[0] for match in derive_topics(profile)}


KEY_RATE_LINKS = ("https://interfax.ru/rate", "https://rbc.ru/rate")


@pytest.fixture
def company_news(source, sample_companies):
    """Пять статей по темам компании U_1: четыре события, из них два риска и возможность."""
    queries = topic_queries("U_1")
    source.articles[queries["macro:key_rate"]] = [
        raw_article(
            "ЦБ повысил ключевую ставку до 18%",
            source="Интерфакс",
            domain="interfax.ru",
            link=KEY_RATE_LINKS[0],
        ),
        raw_article(
            "Банк России повысил ключевую ставку до 18%",
            source="РБК",
            domain="rbc.ru",
            link=KEY_RATE_LINKS[1],
        ),
    ]
    source.articles[queries["macro:fx_rub"]] = [
        raw_article("Рубль укрепился к доллару и евро", days_ago=2, source="ТАСС", domain="tass.ru")
    ]
    source.articles[queries["trade:gruziya"]] = [
        raw_article(
            "Грузия расширила экспорт вина в Россию",
            days_ago=3,
            source="Ведомости",
            domain="vedomosti.ru",
        )
    ]
    source.articles[queries["industry:wholesale_food"]] = [
        raw_article(
            "Оптовики напитков ждут дефицит алюминиевой банки",
            days_ago=4,
            source="Коммерсантъ",
            domain="kommersant.ru",
        )
    ]
    return queries


@pytest.fixture
def key_rate_texts(fetcher):
    for link in KEY_RATE_LINKS:
        fetcher.pages[link] = FetchedArticle(url=link, text="Совет директоров повысил ставку.")

"""Подготовка сводки: профиль → темы → новости → события → тексты статей → агент → проверка.

Каждый шаг сообщает о себе через progress, с цифрами: клиент видит, что происходит.
"""

import time
from collections import defaultdict
from concurrent.futures import Executor, as_completed
from concurrent.futures import TimeoutError as WaitTimeout
from datetime import date, datetime, timedelta

from django.conf import settings
from django.db.models import Count, Min, Q
from django.db.models.functions import TruncDate

from apps.accounts.models import Role
from apps.companies.domain import CompanyProfile
from apps.companies.services import get_profile
from apps.news.application.loading import LoadReport
from apps.news.application.search import FoundArticle, SearchQuery
from apps.news.container import NewsParser
from apps.news.domain.articles import EnrichStatus
from apps.news.domain.catalog import describe_reason
from apps.news.domain.topics import Freshness, TopicMatch, freshness
from apps.news.models import Article, ArticleTopic, Topic

from ..models import Run, Summary
from .brief import Brief, BriefArticle, BriefEvent, BriefTopic, SummaryAgent, topic_leaders_first
from .checks import CheckedSummary, keep_supported
from .progress import RunProgress, StepFailed, StepStatus
from .wording import agree, count, in_outlets

# Темы ждём дольше, чем поиск в API: клиент видит ход работы и готов подождать.
NEWS_BUDGET_SECONDS = 40
READ_BUDGET_SECONDS = 15
CANDIDATE_EVENTS = 200
EVENTS_FOR_AGENT = 20
# В день решения ЦБ все места заняли бы заметки о ставке, и остальные темы компании выпали бы.
EVENTS_PER_TOPIC = 4
ARTICLES_PER_EVENT = 6
TOP_OUTLETS = 3
CHART_OUTLETS = 8
# Яндекс Новости отдают на запрос не больше 10 страниц по 20 статей. Тема, у которой
# столько набралось, упёрлась в глубину поиска и могла не дотянуться до начала периода.
SEARCH_DEPTH = 200
EXPERT_KEYS = ("expert_analysis", "expert_sections", "offers")


class SummaryPipeline:
    def __init__(self, *, parser: NewsParser, agent: SummaryAgent, executor: Executor) -> None:
        self._parser = parser
        self._agent = agent
        self._executor = executor

    def run(self, run: Run, progress: RunProgress) -> dict:
        started = time.monotonic()
        summary = run.summary
        profile = self._profile(summary, progress)
        matches, topics = self._topics(summary, progress)
        articles, outlets, still_loading = self._news(matches, progress)
        # Считаем сразу после поиска, чтобы цифры графиков совпали со статистикой сводки.
        coverage = self._coverage_details(topics, still_loading)
        stories = self._events(summary, progress)
        chosen = pick_events(stories, settings.SUMMARY_EVENTS_FOR_AGENT)
        texts = self._reading(chosen, progress)
        brief = Brief(
            company_id=summary.company_id,
            company_title=run.user.client.company_title,
            industry=profile.okved_name,
            region=profile.region,
            role=summary.role,
            role_title=Role(summary.role).label,
            period_from=self._parser.search.oldest_allowed_date(),
            period_to=self._today(),
            topics=topics,
            events=self._brief_events(chosen, texts),
        )

        progress.check_cancelled()
        draft = self._agent.write_summary(brief, progress)
        progress.check_cancelled()
        checked = self._check(draft, brief, progress)

        result = {
            "id": summary.pk,
            "conversation_id": summary.conversation_id,
            "generated_at": self._parser.clock.now().isoformat(),
            "period": {"from": brief.period_from.isoformat(), "to": brief.period_to.isoformat()},
            "company": {"title": brief.company_title, "industry": profile.okved_name},
            "audience": {"role": brief.role, "title": brief.role_title},
            # ИИ-агент, у которого ничего не вышло, отдаёт черновую сводку и говорит об этом.
            "generator": draft.get("generator", self._agent.name),
            **checked.content,
            # Разбор экспертного агента и реклама к его выводам переходят в сводку как есть.
            **{key: draft[key] for key in EXPERT_KEYS if key in draft},
            "sources": _sources(brief, checked),
            "coverage": coverage,
            "stats": {
                "articles": articles,
                "outlets": outlets,
                "topics": len(topics),
                "events": len(stories),
                "duration_ms": round((time.monotonic() - started) * 1000),
            },
        }
        Summary.objects.filter(pk=summary.pk).update(title=result["title"], result=result)
        return result

    def _profile(self, summary: Summary, progress: RunProgress) -> CompanyProfile:
        progress.check_cancelled()
        progress.step("profile", StepStatus.RUNNING, "Изучаю профиль компании")
        profile = get_profile(summary.company_id)
        if profile is None:
            raise StepFailed("profile", "Данные компании ещё загружаются. Попробуйте через минуту.")
        detail = " · ".join(filter(None, [profile.okved_name, profile.region]))
        progress.step("profile", StepStatus.DONE, "Профиль компании изучен", detail=detail)
        return profile

    def _topics(
        self, summary: Summary, progress: RunProgress
    ) -> tuple[list[TopicMatch], tuple[BriefTopic, ...]]:
        progress.check_cancelled()
        progress.step("topics", StepStatus.RUNNING, "Подбираю темы")
        matches = self._parser.search.resolve_topics(SearchQuery(company_id=summary.company_id))
        topics = tuple(
            BriefTopic(
                id=match.spec.id,
                title=match.spec.title,
                kind=match.spec.kind,
                weight=match.weight,
                reasons=tuple(describe_reason(reason) for reason in match.matched_by),
            )
            for match in matches
        )
        names = ", ".join(topic.title for topic in topics[:3])
        progress.step(
            "topics",
            StepStatus.DONE,
            f"{agree(len(topics), 'Подобрана', 'Подобрано')} "
            f"{count(len(topics), 'тема', 'темы', 'тем')}",
            detail=names + ("…" if len(topics) > 3 else ""),
            items=[{"label": topic.title, "detail": topic.reasons[0]} for topic in topics],
            items_title="Все темы и почему они выбраны",
        )
        return matches, topics

    def _news(
        self, matches: list[TopicMatch], progress: RunProgress
    ) -> tuple[int, int, frozenset[str]]:
        """Догружает устаревшие темы и рассказывает, сколько статей уже нашлось.

        Возвращает число статей, изданий и темы, которые к сроку ещё грузятся.
        """
        progress.check_cancelled()
        topic_ids = [match.spec.id for match in matches]
        now = self._parser.clock.now()
        fetched = dict(Topic.objects.filter(pk__in=topic_ids).values_list("pk", "fetched_at"))
        ttl = self._parser.settings.topic_ttl
        stale = [
            match.spec
            for match in matches
            if freshness(fetched.get(match.spec.id), now, ttl) is not Freshness.FRESH
        ]
        cached = len(matches) - len(stale)
        self._report_search(progress, topic_ids, done=cached)

        def loaded(done: int) -> None:
            progress.check_cancelled()
            self._report_search(progress, topic_ids, done=cached + done)

        # Что не успело к сроку, догрузится в фоне и попадёт в следующую сводку.
        report = self._parser.loader.load(stale, NEWS_BUDGET_SECONDS, on_progress=loaded)
        articles, outlets = self._finish_search(progress, topic_ids, cached, report)
        return articles, outlets, report.pending

    def _report_search(self, progress: RunProgress, topic_ids: list[str], done: int) -> None:
        articles, outlets = self._coverage(topic_ids)
        progress.step(
            "news",
            StepStatus.RUNNING,
            "Ищу новости",
            detail=count(articles, "статья", "статьи", "статей") if articles else "",
            progress={"done": done, "total": len(topic_ids), "unit": "тем"},
            outlets=outlets[:TOP_OUTLETS],
            outlets_total=len(outlets),
        )

    def _finish_search(
        self, progress: RunProgress, topic_ids: list[str], cached: int, report: LoadReport
    ) -> tuple[int, int]:
        articles, outlets = self._coverage(topic_ids)
        if not articles:
            raise StepFailed("news", "Не нашлось новостей по темам компании. Попробуйте позже.")
        problems = []
        if self._parser.using_backup_source:
            problems.append("Яндекс Новости недоступны — взяты ленты изданий за последние сутки")
        # Тема, которую уже грузили раньше или по которой к сроку есть статьи, — не беда:
        # свежее догрузится в фоне.
        searching = set(
            Topic.objects.filter(pk__in=report.pending)
            .filter(Q(fetched_at__isnull=False) | Q(articles__isnull=False))
            .values_list("pk", flat=True)
            .distinct()
        )
        late = len(report.failed) + len(report.pending - searching)
        if late:
            problems.append(
                f"{count(late, 'тема не успела', 'темы не успели', 'тем не успели')} загрузиться"
            )
        window = count(self._parser.settings.window_days, "день", "дня", "дней")
        detail = f"за {window}" + (f" · {cached} из кэша" if cached else "")
        if searching:
            detail += f" · по {count(len(searching), 'теме', 'темам', 'темам')} поиск ещё идёт"
        progress.step(
            "news",
            StepStatus.WARNING if problems else StepStatus.DONE,
            f"{agree(articles, 'Найдена', 'Найдено')} "
            f"{count(articles, 'статья', 'статьи', 'статей')} {in_outlets(len(outlets))}",
            detail="; ".join(problems) or detail,
            outlets=outlets[:TOP_OUTLETS],
            outlets_total=len(outlets),
        )
        return articles, len(outlets)

    def _coverage(self, topic_ids: list[str]) -> tuple[int, list[str]]:
        """Сколько статей за период по темам компании и в каких изданиях, частые первыми."""
        outlets = self._outlet_counts(topic_ids)
        total = sum(articles for _, articles in outlets)
        return total, [name for name, _ in outlets if name]

    def _outlet_counts(self, topic_ids: list[str]) -> list[tuple[str, int]]:
        return list(
            Article.objects.filter(topics__in=topic_ids, published_at__gte=self._period_start())
            .values("source_name")
            .annotate(articles=Count("id", distinct=True))
            .order_by("-articles", "source_name")
            .values_list("source_name", "articles")
        )

    def _coverage_details(
        self, topics: tuple[BriefTopic, ...], still_loading: frozenset[str]
    ) -> dict:
        """Цифры для графиков: сколько статей выходило по дням, сколько разных сюжетов
        по каждой теме и в каких изданиях."""
        topic_ids = [topic.id for topic in topics]
        start = self._period_start()
        timezone = self._parser.settings.timezone
        per_day = dict(
            Article.objects.filter(topics__in=topic_ids, published_at__gte=start)
            .annotate(day=TruncDate("published_at", tzinfo=timezone))
            .values("day")
            .annotate(articles=Count("id", distinct=True))
            .values_list("day", "articles")
        )
        per_topic = {
            row["topic"]: row
            for row in ArticleTopic.objects.filter(
                topic__in=topic_ids, article__published_at__gte=start
            )
            .values("topic")
            .annotate(
                articles=Count("article"),
                stories=Count("article__cluster_id", distinct=True),
                oldest=Min("article__published_at"),
            )
        }
        by_topic = []
        for topic in topics:
            row = per_topic.get(topic.id, {})
            by_topic.append(
                {
                    "id": topic.id,
                    "title": topic.title,
                    "articles": row.get("articles", 0),
                    "stories": row.get("stories", 0),
                }
            )
        first = start.date()
        days = [first + timedelta(days=n) for n in range((self._today() - first).days + 1)]
        # Темы, упёршиеся в глубину поиска или ещё не догруженные, начинаются позже периода:
        # до их первой статьи данные по дням неполные, и график должен это показать.
        cut_off = [
            row["oldest"].astimezone(timezone).date()
            for topic_id, row in per_topic.items()
            if row["articles"] >= SEARCH_DEPTH or topic_id in still_loading
        ]
        complete_from = max(cut_off, default=first)
        outlets = [(name, n) for name, n in self._outlet_counts(topic_ids) if name]
        return {
            "by_day": [{"date": day.isoformat(), "articles": per_day.get(day, 0)} for day in days],
            "by_topic": sorted(by_topic, key=lambda item: -item["stories"]),
            "by_outlet": [{"name": name, "articles": n} for name, n in outlets[:CHART_OUTLETS]],
            "complete_from": complete_from.isoformat() if complete_from > first else None,
        }

    def _events(self, summary: Summary, progress: RunProgress) -> list[FoundArticle]:
        progress.check_cancelled()
        progress.step("events", StepStatus.RUNNING, "Отбираю значимые события")
        query = SearchQuery(
            company_id=summary.company_id,
            limit=CANDIDATE_EVENTS,
            caller=f"summary:{summary.user.get_username()}",
        )
        stories = list(self._parser.search.search(query).articles)
        chosen = min(len(stories), settings.SUMMARY_EVENTS_FOR_AGENT)
        progress.step(
            "events",
            StepStatus.DONE,
            f"Отобрано {count(chosen, 'событие', 'события', 'событий')} из {len(stories)}",
            detail="по важности для компании, свежести и числу изданий, "
            "с распределением между темами",
        )
        return stories

    def _reading(self, chosen: list[FoundArticle], progress: RunProgress) -> dict[str, str]:
        """Скачивает тексты главных статей событий, если их ещё нет. Без текстов агент работает
        по заголовкам и анонсам — хуже, но работает.

        Читаем все события брифа, начиная с главных событий тем: их агент берёт первыми,
        и если время кончится, недочитанными останутся второстепенные."""
        progress.check_cancelled()
        to_read = topic_leaders_first(chosen)
        waiting = [story.id for story in to_read if story.enrich_status == EnrichStatus.PENDING]

        def report(done: int) -> None:
            reading = {"done": done, "total": len(waiting), "unit": "статей"}
            extra = {"progress": reading} if waiting else {}
            progress.step("reading", StepStatus.RUNNING, "Читаю статьи", **extra)

        report(0)
        futures = [self._executor.submit(self._parser.enricher.enrich, pk) for pk in waiting]
        try:
            for done, _ in enumerate(as_completed(futures, timeout=READ_BUDGET_SECONDS), start=1):
                report(done)
        except WaitTimeout:
            pass  # недочитанные статьи worker скачает позже

        texts = dict(
            Article.objects.filter(
                pk__in=[story.id for story in chosen], enrich_status=EnrichStatus.DONE
            ).values_list("pk", "text")
        )
        read = sum(1 for story in to_read if texts.get(story.id))
        if read:
            title = (
                f"{agree(read, 'Прочитана', 'Прочитано')} "
                f"{count(read, 'статья', 'статьи', 'статей')} из {len(to_read)}"
            )
            progress.step("reading", StepStatus.DONE, title)
        else:
            progress.step(
                "reading",
                StepStatus.WARNING,
                "Тексты статей недоступны",
                detail="Анализ по заголовкам и анонсам",
            )
        return texts

    def _brief_events(
        self, chosen: list[FoundArticle], texts: dict[str, str]
    ) -> tuple[BriefEvent, ...]:
        members: dict[str, list[Article]] = defaultdict(list)
        cluster_articles = (
            Article.objects.filter(cluster_id__in=[story.cluster_id for story in chosen])
            .defer("text")
            .order_by("-published_at")
        )
        for article in cluster_articles:
            members[article.cluster_id].append(article)

        events = []
        for story in chosen:
            # Главная статья события — первой: на неё ссылаемся в первую очередь.
            articles = sorted(members[story.cluster_id], key=lambda a: a.pk != story.id)
            events.append(
                BriefEvent(
                    id=story.cluster_id,
                    title=story.title,
                    lead=story.lead,
                    text=texts.get(story.id, ""),
                    published_at=story.published_at,
                    topic_ids=story.topic_ids,
                    score=story.score,
                    articles=tuple(_brief_article(a) for a in articles[:ARTICLES_PER_EVENT]),
                )
            )
        return tuple(events)

    def _check(self, draft: dict, brief: Brief, progress: RunProgress) -> CheckedSummary:
        progress.step("check", StepStatus.RUNNING, "Проверяю ссылки на источники")
        checked = keep_supported(draft, brief)
        confirmed = count(checked.links, "ссылка", "ссылки", "ссылок")
        if checked.dropped:
            dropped = count(checked.dropped, "утверждение", "утверждения", "утверждений")
            progress.step(
                "check",
                StepStatus.WARNING,
                f"Убрано {dropped} без источника",
                detail=f"{agree(checked.links, 'Подтверждена', 'Подтверждено')} {confirmed}",
            )
        else:
            progress.step(
                "check",
                StepStatus.DONE,
                f"{agree(checked.links, 'Подтверждена', 'Подтверждено')} {confirmed} на источники",
            )
        return checked

    def _period_start(self) -> datetime:
        day = self._parser.search.oldest_allowed_date()
        return datetime.combine(day, datetime.min.time(), tzinfo=self._parser.settings.timezone)

    def _today(self) -> date:
        return self._parser.clock.now().astimezone(self._parser.settings.timezone).date()


def _brief_article(article: Article) -> BriefArticle:
    return BriefArticle(
        id=article.pk,
        title=article.title,
        publisher=article.source_name,
        domain=article.source_domain,
        url=article.url or article.source_link,
        published_at=article.published_at,
    )


def pick_events(stories: list[FoundArticle], limit: int) -> list[FoundArticle]:
    """Самые важные события, но не больше EVENTS_PER_TOPIC на главную тему; если других тем
    нет, свободные места снова занимают самые важные."""
    taken: defaultdict[str, int] = defaultdict(int)
    chosen, overflow = [], []
    for story in stories:
        if taken[story.topic_id] < EVENTS_PER_TOPIC:
            taken[story.topic_id] += 1
            chosen.append(story)
        else:
            overflow.append(story)
    return (chosen + overflow)[:limit]


def source_payload(article: BriefArticle) -> dict:
    return {
        "id": article.id,
        "title": article.title,
        "publisher": article.publisher,
        "domain": article.domain,
        "url": article.url,
        "published_at": article.published_at.isoformat(),
    }


def _sources(brief: Brief, checked: CheckedSummary) -> list[dict]:
    by_id = {article.id: article for event in brief.events for article in event.articles}
    return [source_payload(by_id[article_id]) for article_id in checked.article_ids]

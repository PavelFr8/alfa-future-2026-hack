"""Фоновая загрузка оригинальных ссылок и текстов для статей, которые кому-то понадобились."""

import logging
from concurrent.futures import Executor

from ..domain.articles import EnrichStatus, make_lead
from ..models import Article
from .ports import ArticleFetcher, Clock, FetchError

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 2
# Неудачная статья уходит в конец очереди: приоритет запросов пользователей гораздо выше.
RETRY_PRIORITY = 1


class ArticleEnricher:
    def __init__(self, fetcher: ArticleFetcher, clock: Clock, executor: Executor) -> None:
        self._fetcher = fetcher
        self._clock = clock
        self._executor = executor

    def enrich_pending(self, batch_size: int) -> int:
        """Скачивает следующую пачку статей из очереди. Возвращает, сколько статей обработано."""
        waiting = (
            Article.objects.filter(enrich_status=EnrichStatus.PENDING, enrich_priority__gt=0)
            .order_by("-enrich_priority", "-published_at")
            .values_list("pk", flat=True)[:batch_size]
        )
        article_ids = list(waiting)
        for future in [self._executor.submit(self.enrich, pk) for pk in article_ids]:
            future.result()
        return len(article_ids)

    def enrich(self, article_id: str) -> None:
        article = Article.objects.get(pk=article_id)
        try:
            fetched = self._fetcher.fetch(article.source_link)
        except FetchError as error:
            self._record_failure(article, error)
            return
        except Exception as error:
            # Разбор страницы в trafilatura может упасть как угодно, а одна статья
            # не должна останавливать всю очередь.
            logger.exception("Неожиданная ошибка при загрузке статьи %s", article_id)
            self._record_failure(article, error)
            return

        Article.objects.filter(pk=article_id).update(
            url=fetched.url,
            text=fetched.text or "",
            # Анонс из выдачи не трогаем: карточка события не должна меняться оттого, что
            # скачался текст, а первая строка страницы бывает мусором вроде «.».
            lead=article.lead or make_lead(fetched.text),
            enrich_status=EnrichStatus.DONE if fetched.text else EnrichStatus.NO_TEXT,
            enrich_attempts=article.enrich_attempts + 1,
            enrich_error="",
            enriched_at=self._clock.now(),
        )

    def _record_failure(self, article: Article, error: Exception) -> None:
        attempts = article.enrich_attempts + 1
        gave_up = attempts >= MAX_ATTEMPTS
        Article.objects.filter(pk=article.pk).update(
            enrich_attempts=attempts,
            enrich_error=str(error),
            enrich_status=EnrichStatus.FAILED if gave_up else EnrichStatus.PENDING,
            enrich_priority=article.enrich_priority if gave_up else RETRY_PRIORITY,
        )
        logger.warning("Статья %s не скачалась (попытка %d): %s", article.pk, attempts, error)

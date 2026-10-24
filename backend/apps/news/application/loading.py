"""Загрузка устаревших тем запроса: все сразу, в пределах бюджета времени и без двойной работы."""

import logging
import time
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, Executor, Future, wait
from dataclasses import dataclass
from datetime import timedelta

from ..domain.topics import Freshness, TopicSpec, freshness
from ..models import Topic
from .ports import Clock
from .refresh import RefreshStatus, TopicRefresher

logger = logging.getLogger(__name__)

# Раз в секунду сообщаем, сколько тем готово, и проверяем темы, которые грузит кто-то другой.
TICK_SECONDS = 1.0


@dataclass(frozen=True)
class LoadReport:
    pending: frozenset[str]  # не успели к сроку и догружаются в фоне
    failed: frozenset[str]


class TopicLoader:
    """Грузит темы параллельно и ждёт их не дольше бюджета.

    Тему, которую уже грузит другой запрос или worker, второй раз не берёт, а ждёт, пока её
    догрузят. Так сто клиентов одной отрасли, пришедших разом, дают один поиск, а не сто.
    """

    def __init__(
        self,
        refresher: TopicRefresher,
        executor: Executor,
        clock: Clock,
        topic_ttl: timedelta,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._refresher = refresher
        self._executor = executor
        self._clock = clock
        self._topic_ttl = topic_ttl
        self._sleep = sleep
        self._monotonic = monotonic

    def load(
        self,
        topics: list[TopicSpec],
        wait_seconds: float,
        on_progress: Callable[[int], None] | None = None,
    ) -> LoadReport:
        """on_progress получает, сколько тем уже готово: когда очередная тема загрузилась
        и просто раз в TICK_SECONDS, ведь статьи сохраняются постранично и прибывают всё время.
        """
        deadline = self._monotonic() + wait_seconds
        topics = list({spec.id: spec for spec in topics}.values())
        running: dict[Future, str] = {
            self._executor.submit(self._refresher.refresh, spec): spec.id for spec in topics
        }
        pending = {spec.id for spec in topics}
        loaded_by_others: set[str] = set()
        failed: set[str] = set()
        while pending and (left := deadline - self._monotonic()) > 0:
            tick = min(left, TICK_SECONDS)
            if running:
                done, _ = wait(running, timeout=tick, return_when=FIRST_COMPLETED)
            else:
                self._sleep(tick)
                done = set()
            for future in done:
                topic_id = running.pop(future)
                status = self._status(future, topic_id)
                if status is RefreshStatus.BUSY:
                    loaded_by_others.add(topic_id)
                    continue
                pending.discard(topic_id)
                if status is RefreshStatus.FAILED:
                    failed.add(topic_id)
            if loaded_by_others:
                finished, not_loaded = self._finished_by_others(loaded_by_others)
                loaded_by_others -= finished
                pending -= finished
                failed |= not_loaded
            if on_progress is not None:
                on_progress(len(topics) - len(pending))
        return LoadReport(pending=frozenset(pending), failed=frozenset(failed))

    def _status(self, future: Future, topic_id: str) -> RefreshStatus:
        error = future.exception()
        if error is not None:
            logger.error("Тема %s упала при загрузке", topic_id, exc_info=error)
            return RefreshStatus.FAILED
        return future.result().status

    def _finished_by_others(self, topic_ids: set[str]) -> tuple[set[str], set[str]]:
        """Какие из тем, которые грузил кто-то другой, он закончил, и какие из законченных
        так и не стали свежими: например, источник ответил ошибкой."""
        now = self._clock.now()
        finished, not_loaded = set(), set()
        topics = Topic.objects.filter(pk__in=topic_ids)
        for topic_id, refreshing_until, fetched_at in topics.values_list(
            "pk", "refreshing_until", "fetched_at"
        ):
            if refreshing_until is not None and refreshing_until > now:
                continue
            finished.add(topic_id)
            if freshness(fetched_at, now, self._topic_ttl) is not Freshness.FRESH:
                not_loaded.add(topic_id)
        return finished, not_loaded

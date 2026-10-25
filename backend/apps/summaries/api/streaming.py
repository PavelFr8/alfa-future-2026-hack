"""SSE-стрим событий работы агента. События лежат в базе — стрим отдаёт новые по порядку.

Генератор асинхронный: синхронный итератор Django под ASGI сначала дочитывает до конца
и только потом отдаёт, и шаги пришли бы клиенту одной пачкой.
"""

import asyncio
import json
import time

from asgiref.sync import sync_to_async
from django.core.serializers.json import DjangoJSONEncoder
from django.http import StreamingHttpResponse

from apps.news.application.executors import release_connection

from ..application.runs import TERMINAL_EVENTS, close_if_abandoned
from ..models import RunEvent

# Раз в полсекунды: шаг агента длится секунды, а частые запросы к базе на сотне стримов дороги.
POLL_SECONDS = 0.5
# Пустая строка-комментарий раз в 15 секунд, чтобы прокси не закрыли «молчащее» соединение.
PING_SECONDS = 15
MAX_STREAM_SECONDS = 15 * 60


def encode(seq: int, kind: str, data: dict) -> str:
    payload = json.dumps(data, ensure_ascii=False, cls=DjangoJSONEncoder)
    return f"id: {seq}\nevent: {kind}\ndata: {payload}\n\n"


async def run_events(run_id: str, after: int = 0):
    """События работы с номером больше after; заканчивается на result, error или cancelled."""
    last_seq = after
    started = last_sent = time.monotonic()
    while time.monotonic() - started < MAX_STREAM_SECONDS:
        events = await events_after(run_id, last_seq)
        for event in events:
            yield encode(
                event.seq, event.kind, {**event.data, "emitted_at": event.created_at.isoformat()}
            )
            last_seq = event.seq
            if event.kind in TERMINAL_EVENTS:
                return
        if events:
            last_sent = time.monotonic()
        elif time.monotonic() - last_sent > PING_SECONDS:
            closing = await sync_to_async(close_if_abandoned)(run_id)
            if closing is not None:
                yield encode(
                    closing.seq,
                    closing.kind,
                    {**closing.data, "emitted_at": closing.created_at.isoformat()},
                )
                return
            yield ": ping\n\n"
            last_sent = time.monotonic()
        await asyncio.sleep(POLL_SECONDS)


@sync_to_async
def events_after(run_id: str, seq: int) -> list[RunEvent]:
    """Новые события работы. Соединение с базой сразу уходит обратно в пул: стрим живёт до
    15 минут, и держи он соединение всё это время, сотня зрителей заняла бы всю базу."""
    try:
        return list(RunEvent.objects.filter(run_id=run_id, seq__gt=seq).order_by("seq"))
    finally:
        release_connection()


def event_stream(run_id: str, after: int = 0) -> StreamingHttpResponse:
    response = StreamingHttpResponse(
        run_events(run_id, after), content_type="text/event-stream; charset=utf-8"
    )
    response["Cache-Control"] = "no-store"
    # Иначе nginx копит ответ в буфере, и шаги приходят пачкой в конце.
    response["X-Accel-Buffering"] = "no"
    return response

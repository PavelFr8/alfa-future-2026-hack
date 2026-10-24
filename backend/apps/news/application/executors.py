from concurrent.futures import Future, ThreadPoolExecutor

from django.db import connection, connections


class DatabaseThreadPool(ThreadPoolExecutor):
    """ThreadPoolExecutor, который закрывает соединения с БД, открытые задачей в своём потоке."""

    def submit(self, fn, /, *args, **kwargs) -> Future:
        return super().submit(_close_connections_after, fn, *args, **kwargs)


def release_connection() -> None:
    """Возвращает соединение этого потока в пул, пока поток ждёт сеть: так десятки потоков,
    ждущих Яндекс или открытый стрим, не занимают базу. Посреди транзакции (так идут тесты)
    соединение закрывать нельзя."""
    if not connection.in_atomic_block:
        connection.close()


def _close_connections_after(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    finally:
        connections.close_all()

from concurrent.futures import Future, ThreadPoolExecutor

from django.db import connections


class DatabaseThreadPool(ThreadPoolExecutor):
    """ThreadPoolExecutor, который закрывает соединения с БД, открытые задачей в своём потоке."""

    def submit(self, fn, /, *args, **kwargs) -> Future:
        return super().submit(_close_connections_after, fn, *args, **kwargs)


def _close_connections_after(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    finally:
        connections.close_all()

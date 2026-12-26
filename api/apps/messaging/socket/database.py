"""Lets many open connections share a few database connections. None is held while a socket waits."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from django.db import close_old_connections

MAX_CONNECTIONS = 10


class DatabaseThreads:
    """Each thread keeps at most one database connection, so there are never more of them than threads."""

    def __init__(self, size: int = MAX_CONNECTIONS) -> None:
        self._threads = ThreadPoolExecutor(size, thread_name_prefix="socket-database")

    async def run[T](self, call: Callable[[], T]) -> T:
        def guarded() -> T:
            close_old_connections()
            try:
                return call()
            finally:
                close_old_connections()

        return await asyncio.get_running_loop().run_in_executor(self._threads, guarded)

    def close(self) -> None:
        self._threads.shutdown(wait=False, cancel_futures=True)

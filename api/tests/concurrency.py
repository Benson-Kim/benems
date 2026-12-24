"""Running calls at the same time on separate database connections, without sleeping."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable

from django.db import connection, connections


def together(*calls: Callable[[], object]) -> list[object]:
    """Run the calls at once, each on its own connection, and return each result or exception."""
    barrier = threading.Barrier(len(calls), timeout=20)
    results: list[object] = [None] * len(calls)

    def run(index: int, call: Callable[[], object]) -> None:
        try:
            barrier.wait()
            results[index] = call()
        except Exception as error:
            results[index] = error
        finally:
            connections["default"].close()

    workers = [threading.Thread(target=run, args=(index, call)) for index, call in enumerate(calls)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(30)
    assert not any(worker.is_alive() for worker in workers)
    return results


def blocked(call: Callable[[], object]) -> Callable[[], object]:
    """Start the call on its own connection, return once it waits for a lock this connection holds, and hand
    back a function that waits for its result or exception."""
    results: list[object] = []

    def run() -> None:
        try:
            results.append(call())
        except Exception as error:
            results.append(error)
        finally:
            connections["default"].close()

    worker = threading.Thread(target=run)
    worker.start()
    deadline = time.monotonic() + 20
    with connection.cursor() as cursor:
        waiting = False
        while not waiting:
            assert worker.is_alive(), results
            assert time.monotonic() < deadline, "the call never waited"
            # Other sessions' activity is read once per transaction unless the snapshot is cleared.
            cursor.execute("SELECT pg_stat_clear_snapshot()")
            cursor.execute(
                "SELECT EXISTS (SELECT 1 FROM pg_stat_activity WHERE pg_backend_pid() = ANY (pg_blocking_pids(pid)))"
            )
            (waiting,) = cursor.fetchone()

    def result() -> object:
        worker.join(30)
        assert not worker.is_alive()
        return results[0]

    return result

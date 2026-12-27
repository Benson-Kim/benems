"""The background worker's loop. Apps register what they do; the loop knows nothing about documents or exports."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from datetime import datetime, timedelta

from django.db import DatabaseError, close_old_connections
from django.utils import timezone

from apps.filestore.holds import HELD_FOR, RECOVERY_WINDOW, SWEEP_LEASE, about, bring_back, held_ids
from apps.filestore.models import DiscardedObject, LeasedJob
from apps.filestore.storage import ObjectStorage, StorageError, object_storage
from apps.platform.services.lock_order import LockRank, assert_lock_rank
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

logger = logging.getLogger(__name__)

IDLE_SECONDS = 1.0
HOUSEKEEPING_SECONDS = 60.0
_SWEEP_LIMIT = 200
# A store that is down answers slowly, so a round ends after this many failures in a row.
_SWEEP_FAILURES = 3
# No removal starts later than this into a round. The rest of the lease is for the one that has started to end.
_SWEEP_SECONDS = 300.0

# Handles one due job; returns False when there was none.
Step = Callable[[datetime], bool]
Chore = Callable[[datetime], object]

_steps: dict[str, Step] = {}
_chores: dict[str, Chore] = {}
_queues: dict[str, type[LeasedJob]] = {}


def register(name: str, queue: type[LeasedJob], step: Step, chore: Chore | None = None) -> None:
    _queues[name] = queue
    _steps[name] = step
    if chore is not None:
        register_chore(name, chore)


def register_chore(name: str, chore: Chore) -> None:
    """Regular clearing-up, for an app with jobs or without."""
    _chores[name] = chore


def _claim_due(now: datetime) -> list[str]:
    """The keys this worker alone may remove now. The files of people under a hold are put off instead."""
    due = DiscardedObject.objects.filter(
        DiscardedObject.unleased(now), delete_after__lte=now, removed=False, recall=False
    )
    with rls_transaction(SYSTEM_CONTEXT):
        if not due.exists():
            return []
        held = held_ids()
        assert_lock_rank(LockRank.DOMAIN_AGGREGATE, "discarded files")
        rows = due.order_by("delete_after", "key").select_for_update(skip_locked=True)
        found = DiscardedObject.objects.filter(key__in=list(rows.values_list("key", flat=True)[:_SWEEP_LIMIT]))
        found.filter(about(held)).update(delete_after=now + HELD_FOR)
        free = found.exclude(about(held))
        keys = list(free.order_by("delete_after", "key").values_list("key", flat=True))
        free.update(swept_at=now, lease_until=now + SWEEP_LEASE)
        return keys


def _let_go(keys: list[str], now: datetime) -> None:
    """Files the store was never asked about need not wait for the lease to end."""
    if keys:
        with rls_transaction(SYSTEM_CONTEXT):
            mine = DiscardedObject.objects.filter(lease_until=now + SWEEP_LEASE)
            mine.filter(key__in=keys).update(lease_until=None)


def _confirm_removed(keys: list[str], now: datetime) -> None:
    """A hold placed while the store was being asked could not see that these files were going."""
    if not keys:
        return
    with rls_transaction(SYSTEM_CONTEXT):
        held = held_ids()
        assert_lock_rank(LockRank.DOMAIN_AGGREGATE, "discarded files")
        gone = DiscardedObject.objects.filter(key__in=keys)
        gone.update(removed=True, swept_at=now, lease_until=None)
        gone.filter(about(held)).update(recall=True)


def sweep_discarded(now: datetime, storage: ObjectStorage | None = None) -> int:
    """Delete objects that are due. One that cannot be deleted stays listed, and is tried again once its lease ends:
    a request that got no answer may still reach the store."""
    store = storage or object_storage()
    started = time.monotonic()
    claimed = _claim_due(now)
    removed: list[str] = []
    asked = failures = 0
    for key in claimed:
        if failures == _SWEEP_FAILURES or time.monotonic() - started >= _SWEEP_SECONDS:
            break
        asked += 1
        try:
            store.delete(key)
        except StorageError:
            logger.warning("Stored object could not be deleted", extra={"event": "object_delete_failed"})
            failures += 1
            continue
        failures = 0
        removed.append(key)
    _let_go(claimed[asked:], now)
    _confirm_removed(removed, now)
    bring_back(store, now)
    with rls_transaction(SYSTEM_CONTEXT):
        DiscardedObject.objects.filter(removed=True, recall=False, swept_at__lte=now - RECOVERY_WINDOW).delete()
    return len(removed)


def oldest_wait(now: datetime) -> timedelta:
    """How long the job that is most overdue has been waiting."""
    with rls_transaction(SYSTEM_CONTEXT):
        waits = [
            queue._default_manager.filter(queue.due(now)).order_by("queued_at").values_list("queued_at", flat=True)[:1]
            for queue in _queues.values()
        ]
        oldest = [queued for wait in waits for queued in wait if queued is not None]
    return now - min(oldest) if oldest else timedelta(0)


def run_once() -> bool:
    """One job from each queue. A failure in one never stops the others."""
    worked = False
    for name, step in _steps.items():
        try:
            worked = step(timezone.now()) or worked
        except DatabaseError:
            raise
        except Exception:
            logger.exception("Background job failed", extra={"event": "file_job_failed", "queue": name})
    return worked


def housekeeping(now: datetime) -> None:
    """Every chore gets its turn, whatever happens to the others. Each is told the time at which it starts, since a
    lease counted from an earlier moment would end too soon."""
    started = time.monotonic()
    for name, chore in {**_chores, "stored objects": sweep_discarded}.items():
        try:
            chore(now + timedelta(seconds=time.monotonic() - started))
        except Exception:
            logger.exception("Clearing up failed", extra={"event": "file_chore_failed", "chore": name})
    age = int(oldest_wait(now).total_seconds())
    logger.info("File queue age", extra={"event": "file_queue_age_seconds", "seconds": age})


def drain() -> None:
    """Work until nothing is due."""
    housekeeping(timezone.now())
    while run_once():
        pass
    sweep_discarded(timezone.now())


def run_until(stop: threading.Event) -> None:
    next_housekeeping = 0.0
    while not stop.is_set():
        close_old_connections()
        try:
            if time.monotonic() >= next_housekeeping:
                next_housekeeping = time.monotonic() + HOUSEKEEPING_SECONDS
                housekeeping(timezone.now())
            worked = run_once()
        except DatabaseError:
            logger.exception("The worker lost the database", extra={"event": "file_worker_database_error"})
            worked = False
        if not worked:
            stop.wait(IDLE_SECONDS)

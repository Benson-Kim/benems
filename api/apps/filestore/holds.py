"""Stored files of people under a legal hold: kept from the sweep, and brought back if a hold came just after it."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable, Collection
from datetime import datetime, timedelta

from django.db.models import Q

from apps.filestore.models import DiscardedObject
from apps.filestore.storage import ObjectStorage, StorageError
from apps.platform.services.lock_order import LockRank, assert_lock_rank
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

logger = logging.getLogger(__name__)

# How long a removed file can still be brought back. The store keeps removed versions for at least this long.
RECOVERY_WINDOW = timedelta(hours=24)
# How long one worker has a file to itself while it asks the store about it.
SWEEP_LEASE = timedelta(minutes=15)
# How long a file of someone under a hold is left alone before the sweep looks again.
HELD_FOR = timedelta(hours=24)

# Answers with the ids of everyone under a hold and of the records about them. It takes the lock that keeps any
# hold from being placed until the transaction ends.
HeldIds = Callable[[], Collection[uuid.UUID]]
_held_ids: list[HeldIds] = []


def register_held_ids(find: HeldIds) -> None:
    """Called once, by the app that keeps legal holds."""
    _held_ids[:] = [find]


def held_ids() -> Collection[uuid.UUID]:
    if not _held_ids:
        raise RuntimeError("Nothing says who is under a legal hold, so no stored file can be removed.")
    return _held_ids[0]()


def about(ids: Collection[uuid.UUID]) -> Q:
    return Q(record_id__in=ids) | Q(scope_id__in=ids)


def recall_removed(ids: Collection[uuid.UUID], now: datetime) -> None:
    """Have the files of these people that the sweep has just removed, or is removing now, brought back. Call it in
    the transaction that places the hold. The worker does the rest within a minute, or once the lease ends when another
    one stopped halfway: only a worker may change what is stored, and it tries again for as long as the store is
    down."""
    assert_lock_rank(LockRank.DOMAIN_AGGREGATE, "discarded files")
    DiscardedObject.objects.filter(about(ids), swept_at__gte=now - RECOVERY_WINDOW).update(recall=True)


def bring_back(store: ObjectStorage, now: datetime) -> int:
    """A file that another worker may still be removing waits until that worker is done or its lease has ended."""
    recalled = DiscardedObject.objects.filter(DiscardedObject.unleased(now), recall=True)
    with rls_transaction(SYSTEM_CONTEXT):
        keys = list(recalled.order_by("key").values_list("key", flat=True))
    returned = 0
    for key in keys:
        try:
            is_back = store.undelete(key)
        except StorageError:
            logger.warning("Stored object could not be recovered", extra={"event": "object_recovery_delayed"})
            continue
        with rls_transaction(SYSTEM_CONTEXT):
            row = recalled.filter(key=key)
            if is_back:
                returned += row.update(recall=False, removed=False, swept_at=None, delete_after=now + HELD_FOR)
            else:
                logger.error("A file under a legal hold is lost", extra={"event": "held_object_lost", "key": key})
                row.delete()
    return returned

"""The order in which finance locks records, within the rank that records share.

``apps.platform.services.lock_order`` puts accounts and the event before all of them, and the audit event after.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from enum import IntEnum

from apps.platform.services.lock_order import LockRank, assert_lock_rank


class Step(IntEnum):
    SCHOOL = 1
    STUDENT = 2
    RECEIPT = 3
    POOL = 4
    WITHDRAWAL = 5
    LINE = 6
    RECORD = 7
    ALLOCATION = 8
    VOUCHER = 9
    FX_TRANSFER = 10
    REFUND = 11
    FX_LOT = 12
    # The gap is deliberate: these numbers fix the order for work that is locked before it is posted.
    FISCAL_PERIOD = 17
    LEDGER_ACCOUNT = 18
    # Approving a rate holds nothing else.
    FX_QUOTE = 19


def before_locking(step: Step, ids: Iterable[uuid.UUID] = ()) -> None:
    """Call immediately before locking rows. ``ids`` names those that may be locked again later."""
    assert_lock_rank(LockRank.DOMAIN_AGGREGATE, step.name.lower(), step=step, names=[(step.name, one) for one in ids])

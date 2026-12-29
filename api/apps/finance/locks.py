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
    COMMITTEE_GOVERNANCE_RECORD = 12
    BUDGET_CHANGE = 13
    BUDGET = 14
    GOVERNANCE_LINE = 15
    ENCUMBRANCE = 16


def before_locking(step: Step, ids: Iterable[uuid.UUID] = ()) -> None:
    """Call immediately before locking rows. ``ids`` names those that may be locked again later."""
    assert_lock_rank(LockRank.DOMAIN_AGGREGATE, step.name.lower(), step=step, names=[(step.name, one) for one in ids])

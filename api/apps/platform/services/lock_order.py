"""The one order in which every transaction takes its locks, so no two can wait on each other.

Whoever takes a lock names its rank first. A transaction may take locks of one rank in any number, in ascending
order of id, but never goes back to a lower one. ``step`` orders the locks within a rank that differ in kind.
A lock the transaction already holds can be taken again at any time, since that waits for nobody.
"""

from __future__ import annotations

from collections.abc import Hashable, Iterable
from dataclasses import dataclass
from enum import IntEnum
from typing import Any

from django.conf import settings
from django.db import connection

_ATTRIBUTE = "_benems_locks_taken"


class LockRank(IntEnum):
    IDEMPOTENCY = 1
    # Each person's own lock, sorted by kind and id, then all holds, then publications.
    SUBJECT_HOLD_PUBLICATION = 2
    # The roster of administrators, then the name of an event or school.
    ROSTER_AND_SCOPE_NAME = 3
    ACCOUNTS = 4
    SCOPE_NODE = 5
    # What others belong to: a workspace, a donor, a scholarship cycle, a survey.
    GOVERNANCE_CONTAINER = 6
    # Sessions, grants, memberships, invitations, devices, key packages, rubrics.
    GRANTS_DEVICES_RULES = 7
    # The records themselves, with subject keys, legal holds and erasure requests.
    DOMAIN_AGGREGATE = 8
    # Rows are only ever added here.
    OUTBOX = 9
    KEY_TRANSPARENCY = 10
    # What a request ends with: the count of what the person read, then the audit chain, which everyone waits for.
    AUDIT_CHAIN = 11


class LockOrderViolationError(RuntimeError):
    """A transaction asked for a lock that must come before one it already holds."""


@dataclass(slots=True)
class _Taken:
    transaction: object
    rank: LockRank
    step: int
    label: str
    names: set[Hashable]


def _current_transaction() -> object | None:
    """The outermost block of this connection, which is what the locks are held for. A block that a test opened
    around the whole test does not count: each request inside it stands for a transaction of its own."""
    blocks: list[Any] = connection.atomic_blocks
    return next((block for block in blocks if not getattr(block, "_from_testcase", False)), None)


def assert_lock_rank(rank: LockRank, label: str, *, step: int = 0, names: Iterable[Hashable] = ()) -> None:
    """Call immediately before taking a lock. ``names`` says which ones, for locks a transaction may take twice.

    Checked where ``CHECK_LOCK_ORDER`` is on: a wrong order is a mistake in the code, found by any test that reaches
    it, and not something a person's request should fail on."""
    if not settings.CHECK_LOCK_ORDER:
        return
    current = _current_transaction()
    if current is None:
        return
    taken: _Taken | None = getattr(connection, _ATTRIBUTE, None)
    if taken is None or taken.transaction is not current:
        setattr(connection, _ATTRIBUTE, _Taken(current, rank, step, label, set(names)))
        return
    wanted = set(names)
    if wanted and wanted <= taken.names:
        return
    if (rank, step) < (taken.rank, taken.step):
        raise LockOrderViolationError(
            f"{label} ({rank.name}, {rank.value}) was locked after {taken.label} "
            f"({taken.rank.name}, {taken.rank.value})."
        )
    taken.rank, taken.step, taken.label = rank, step, label
    taken.names |= wanted

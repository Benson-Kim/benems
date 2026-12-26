from __future__ import annotations

import uuid

from django.db import connection

from apps.platform.services.lock_order import LockRank, assert_lock_rank


def _take_turns(name: str) -> None:
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", [name])


def lock_subject(subject_kind: str, subject_id: uuid.UUID) -> None:
    """Placing a legal hold and erasing the same person take turns. Held to the end of the transaction."""
    assert_lock_rank(LockRank.SUBJECT_HOLD_PUBLICATION, f"{subject_kind} subject", names=[(subject_kind, subject_id)])
    _take_turns(f"subject:{subject_kind}:{subject_id}")


def lock_holds() -> None:
    """Placing any legal hold and each step of the purge take turns. Held to the end of the transaction.

    Take it after ``lock_subject`` and before locking any row."""
    assert_lock_rank(LockRank.SUBJECT_HOLD_PUBLICATION, "legal holds", step=1, names=["legal holds"])
    _take_turns("legal-holds")

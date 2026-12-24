from __future__ import annotations

import uuid

from django.db import connection


def lock_subject(subject_kind: str, subject_id: uuid.UUID) -> None:
    """Placing a legal hold and erasing the same person take turns. Held to the end of the transaction."""
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", [f"subject:{subject_kind}:{subject_id}"]
            )

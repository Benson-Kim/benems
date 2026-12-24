"""Delete records whose purpose has ended."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from django.contrib.sessions.models import Session
from django.db.models import QuerySet

from apps.detection.domain.limits import WINDOWS
from apps.detection.models import ReadMark
from apps.imports.services.batches import clear_old_rows
from apps.platform.models import IdempotencyRecord, OutboxMessage, RateLimitBucket
from apps.platform.services.personal_data import Subject, registry
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.retention.models import LegalHold

SENT_MESSAGE_AGE = timedelta(days=30)
IMPORT_VALUES_AGE = timedelta(days=30)
# Longer than any rate-limit window.
RATE_LIMIT_AGE = timedelta(days=2)
DELETE_AT_ONCE = 500


def _delete(rows: QuerySet[Any]) -> int:
    """In small transactions, so a large backlog is worked off instead of failing whole every night."""
    deleted = 0
    while True:
        with rls_transaction(SYSTEM_CONTEXT):
            keys = list(rows.select_for_update(skip_locked=True).values_list("pk", flat=True)[:DELETE_AT_ONCE])
            deleted += int(rows.model._default_manager.filter(pk__in=keys).delete()[0])
        if len(keys) < DELETE_AT_ONCE:
            return deleted


def purge_expired(*, now: datetime) -> dict[str, int]:
    """What a legal hold covers stays until the hold ends: messages, stored replies and imported rows. Counters
    and browser sessions go at their time, since they say nothing the audit trail does not keep."""
    with rls_transaction(SYSTEM_CONTEXT):
        holds = set(LegalHold.objects.filter(released_at__isnull=True).values_list("subject_kind", "subject_id"))
        held = [person for kind, subject_id in sorted(holds) for person in _everything_known_about(kind, subject_id)]
    replies = IdempotencyRecord.objects.filter(expires_at__lte=now)
    sent = OutboxMessage.objects.filter(status=OutboxMessage.Status.SENT, sent_at__lte=now - SENT_MESSAGE_AGE)
    return {
        "idempotency_records": _delete(_not_held(replies, held)),
        "outbox_messages": _delete(_not_held(sent, held)),
        "rate_limit_buckets": _delete(RateLimitBucket.objects.filter(window_start__lte=now - RATE_LIMIT_AGE)),
        "read_marks": _delete(ReadMark.objects.filter(last_read_at__lte=now - max(WINDOWS.values()))),
        "browser_sessions": _delete(Session.objects.filter(expire_date__lte=now)),
        "import_rows_cleared": clear_old_rows(now=now, before=now - IMPORT_VALUES_AGE, held=held),
    }


def _not_held(rows: QuerySet[Any], held: list[Subject]) -> QuerySet[Any]:
    with rls_transaction(SYSTEM_CONTEXT):
        kept = {pk for person in held for pk in registry.rows_of(rows.model, person).values_list("pk", flat=True)}
    return rows.exclude(pk__in=kept)


def _everything_known_about(kind: str, subject_id: uuid.UUID) -> list[Subject]:
    """With merged records and identifiers. A hold outlasts the record it names, whose id alone then counts."""
    return (registry.load_subject(kind, subject_id) or Subject(kind, subject_id)).for_each_id()

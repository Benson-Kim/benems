"""Delete records whose purpose has ended."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from django.contrib.sessions.models import Session
from django.db import connection
from django.db.models import Q, QuerySet

from apps.detection.domain.limits import WINDOWS
from apps.detection.models import ReadMark
from apps.imports.services.batches import clear_old_rows
from apps.platform.db.append_only import RETENTION_PURGE_SETTING
from apps.platform.models import IdempotencyRecord, OutboxMessage, RateLimitBucket
from apps.platform.services.personal_data import Subject, registry
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.retention.models import LegalHold
from apps.retention.services.locks import lock_holds
from apps.surveys.services.campaigns import close_finished_campaigns
from apps.surveys.services.upkeep import expired_anonymous_responses, expired_drafts

FINISHED_MESSAGE_AGE = timedelta(days=30)
IMPORT_VALUES_AGE = timedelta(days=30)
# Longer than any rate-limit window.
RATE_LIMIT_AGE = timedelta(days=2)
DELETE_AT_ONCE = 500


def _held_people() -> list[Subject]:
    """Everyone under a legal hold. No hold can be placed until this transaction ends."""
    lock_holds()
    holds = set(LegalHold.objects.filter(released_at__isnull=True).values_list("subject_kind", "subject_id"))
    return [person for kind, subject_id in sorted(holds) for person in _everything_known_about(kind, subject_id)]


def _everything_known_about(kind: str, subject_id: uuid.UUID) -> list[Subject]:
    """With merged records and identifiers. A hold outlasts the record it names, whose id alone then counts."""
    return (registry.load_subject(kind, subject_id) or Subject(kind, subject_id)).for_each_id()


def held_record_ids() -> set[uuid.UUID]:
    """Every id a stored file of someone under a hold can be filed under."""
    return {one for person in _held_people() for one in (person.subject_id, *person.records)}


def _open_purge() -> None:
    """Let this transaction, and no other, delete rows that are otherwise never deleted. The database still checks
    that each one is old enough."""
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT set_config(%s, 'on', true)", [RETENTION_PURGE_SETTING])


def _delete(rows: QuerySet[Any], *, unless_held: bool = False, append_only: bool = False) -> int:
    """In small transactions, so a large backlog is worked off instead of failing whole every night.

    ``append_only`` rows are read without a lock: nothing changes them, and a table with no rule for changing its rows
    shows none of them to a read that locks."""
    model, deleted = rows.model, 0
    remaining = rows.order_by("pk")
    while True:
        with rls_transaction(SYSTEM_CONTEXT):
            if append_only:
                _open_purge()
            held = _held_people() if unless_held else []
            due = remaining if append_only else remaining.select_for_update(skip_locked=True)
            keys = list(due.values_list("pk", flat=True)[:DELETE_AT_ONCE])
            about_held = [registry.rows_of(model, person).filter(pk__in=keys) for person in held]
            kept = {pk for found in about_held for pk in found.values_list("pk", flat=True)}
            deleted += int(model._default_manager.filter(pk__in=set(keys) - kept).delete()[0])
        if len(keys) < DELETE_AT_ONCE:
            return deleted
        remaining = rows.filter(pk__gt=keys[-1]).order_by("pk")


def purge_expired(*, now: datetime) -> dict[str, int]:
    """What a legal hold covers stays until the hold ends: messages, stored replies and imported rows. Counters
    and browser sessions go at their time, since they say nothing the audit trail does not keep."""
    replies = IdempotencyRecord.objects.filter(expires_at__lte=now)
    finished = OutboxMessage.objects.exclude(status=OutboxMessage.Status.PENDING)
    before = now - FINISHED_MESSAGE_AGE
    # A message that was never sent has only the time of its last try.
    messages = finished.filter(Q(sent_at__lte=before) | Q(sent_at__isnull=True, available_at__lte=before))
    return {
        "idempotency_records": _delete(replies, unless_held=True),
        "outbox_messages": _delete(messages, unless_held=True),
        "rate_limit_buckets": _delete(RateLimitBucket.objects.filter(window_start__lte=now - RATE_LIMIT_AGE)),
        "read_marks": _delete(ReadMark.objects.filter(last_read_at__lte=now - max(WINDOWS.values()))),
        "browser_sessions": _delete(Session.objects.filter(expire_date__lte=now)),
        "survey_campaigns_closed": close_finished_campaigns(now=now),
        "survey_drafts": _delete(expired_drafts(now), unless_held=True),
        "anonymous_survey_responses": _delete(expired_anonymous_responses(now), append_only=True),
        "import_rows_cleared": clear_old_rows(now=now, before=now - IMPORT_VALUES_AGE, held=_held_people),
    }

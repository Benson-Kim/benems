"""Transactional outbox: events are written in the same transaction as the change that caused them."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from django.utils import timezone

from apps.platform.models import OutboxMessage
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction


def enqueue_outbox_event(
    event_type: str,
    payload: Mapping[str, Any],
    *,
    available_at: datetime | None = None,
) -> OutboxMessage:
    if not event_type.strip():
        raise ValueError("event_type is required.")
    with rls_transaction(SYSTEM_CONTEXT):
        return OutboxMessage.objects.create(
            event_type=event_type.strip(),
            payload=dict(payload),
            available_at=available_at or timezone.now(),
        )

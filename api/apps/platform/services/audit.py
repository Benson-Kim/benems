"""Hash-chained audit events: each event's hash covers its content and the previous event's hash."""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from django.db import connection
from django.utils import timezone

from apps.platform.http.request_id import current_request_id
from apps.platform.models import AuditEvent
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

GENESIS_HASH = "0" * 64
# Serializes chain appends across workers; the value is an arbitrary fixed advisory-lock key.
_AUDIT_CHAIN_LOCK = 7_150_301_001


def canonical_event_hash(
    *,
    prev_hash: str,
    event_id: uuid.UUID,
    created_at: datetime,
    actor_id: uuid.UUID | None,
    actor_role: str,
    action: str,
    resource_type: str,
    resource_id: str,
    outcome: str,
    policy_id: str,
    request_id: str,
    ip_hash: str,
    metadata: Mapping[str, Any],
) -> str:
    body = {
        "prev_hash": prev_hash,
        "id": str(event_id),
        "created_at": created_at.isoformat(),
        "actor_id": str(actor_id) if actor_id else None,
        "actor_role": actor_role,
        "action": action,
        "resource_type": resource_type,
        "resource_id": resource_id,
        "outcome": outcome,
        "policy_id": policy_id,
        "request_id": request_id,
        "ip_hash": ip_hash,
        "metadata": dict(metadata),
    }
    encoded = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def chain_head() -> AuditEvent | None:
    """The newest event: the highest sequence, or for a chain written before sequences existed, the
    event no other event points back to."""
    head = AuditEvent.objects.filter(sequence__isnull=False).order_by("-sequence").first()
    if head is not None:
        return head
    successors = AuditEvent.objects.values("prev_hash")
    return AuditEvent.objects.exclude(event_hash__in=successors).first()


def record_audit_event(
    *,
    action: str,
    resource_type: str,
    outcome: str,
    actor_id: uuid.UUID | None = None,
    actor_role: str = "",
    resource_id: str = "",
    policy_id: str = "",
    request_id: str = "",
    ip_hash: str = "",
    metadata: Mapping[str, Any] | None = None,
) -> AuditEvent:
    """Append one event to the chain.

    On the production database the chain lock is held until the caller's outermost transaction ends, so record the
    event as the last step of a business transaction. lock_timeout (5 s) bounds any wait, and the
    unique prev_hash makes a forked chain fail rather than commit.
    """
    if outcome not in AuditEvent.Outcome.values:
        raise ValueError(f"Unknown audit outcome {outcome!r}.")
    clean_metadata = dict(metadata or {})
    request_id = request_id or current_request_id.get()
    with rls_transaction(SYSTEM_CONTEXT):
        if connection.vendor == "postgresql":
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(%s)", [_AUDIT_CHAIN_LOCK])
        head = chain_head()
        prev_hash = head.event_hash if head is not None else GENESIS_HASH
        sequence = (head.sequence or 0) + 1 if head is not None else 1
        event_id = uuid.uuid4()
        created_at = timezone.now()
        event_hash = canonical_event_hash(
            prev_hash=prev_hash,
            event_id=event_id,
            created_at=created_at,
            actor_id=actor_id,
            actor_role=actor_role,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            outcome=outcome,
            policy_id=policy_id,
            request_id=request_id,
            ip_hash=ip_hash,
            metadata=clean_metadata,
        )
        return AuditEvent.objects.create(
            id=event_id,
            actor_id=actor_id,
            actor_role=actor_role,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            outcome=outcome,
            policy_id=policy_id,
            request_id=request_id,
            ip_hash=ip_hash,
            metadata=clean_metadata,
            created_at=created_at,
            sequence=sequence,
            prev_hash=prev_hash,
            event_hash=event_hash,
        )


def verify_audit_chain() -> tuple[int, str | None]:
    """Walk the chain from the genesis hash, recomputing every event's hash.

    Returns the number of events verified and the id of the first event that fails, or None when the
    whole chain is intact and no event is left outside it.
    """
    with rls_transaction(SYSTEM_CONTEXT):
        by_prev = {event.prev_hash: event for event in AuditEvent.objects.all()}
        prev_hash, visited = GENESIS_HASH, set[uuid.UUID]()
        while (event := by_prev.get(prev_hash)) is not None:
            expected = canonical_event_hash(
                prev_hash=event.prev_hash,
                event_id=event.id,
                created_at=event.created_at,
                actor_id=event.actor_id,
                actor_role=event.actor_role,
                action=event.action,
                resource_type=event.resource_type,
                resource_id=event.resource_id,
                outcome=event.outcome,
                policy_id=event.policy_id,
                request_id=event.request_id,
                ip_hash=event.ip_hash,
                metadata=event.metadata,
            )
            if expected != event.event_hash:
                return len(visited), str(event.id)
            visited.add(event.id)
            prev_hash = event.event_hash
        outside = next((event for event in by_prev.values() if event.id not in visited), None)
        return len(visited), str(outside.id) if outside is not None else None

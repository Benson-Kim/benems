"""Hash-chained audit events: each event's hash covers its content and the previous event's hash."""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from django.db import connection
from django.utils import timezone

from apps.platform.http.request_id import current_request_id
from apps.platform.models import AuditEvent
from apps.platform.services.lock_order import LockRank, assert_lock_rank
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

GENESIS_HASH = "0" * 64
# Serializes chain appends across workers; the value is an arbitrary fixed advisory-lock key.
_AUDIT_CHAIN_LOCK = 7_150_301_001


def canonical_event_hash(
    *,
    sequence: int,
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
        "sequence": sequence,
        "prev_hash": prev_hash,
        "id": str(event_id),
        "created_at": created_at.astimezone(UTC).isoformat(),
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
    encoded = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def chain_head() -> AuditEvent | None:
    return AuditEvent.objects.filter(sequence__isnull=False).order_by("-sequence").first()


def _as_stored(metadata: Mapping[str, Any] | None) -> dict[str, Any]:
    """The metadata as the database will return it, so the hash covers exactly what is read back. Fractions are
    kept as text, because the database may write a large one back as a whole number."""
    encoded = json.dumps(dict(metadata or {}), default=str, allow_nan=False)
    stored: dict[str, Any] = json.loads(encoded, parse_float=str)
    return stored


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
    clean_metadata = _as_stored(metadata)
    request_id = request_id or current_request_id.get()
    with rls_transaction(SYSTEM_CONTEXT):
        assert_lock_rank(LockRank.AUDIT_CHAIN, "audit chain", step=1)
        if connection.vendor == "postgresql":
            with connection.cursor() as cursor:
                # Deferred foreign-key checks lock the rows they point at. Left until commit they would wait
                # for those rows while holding the chain lock, which the rows' holder may be waiting for.
                cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
                cursor.execute("SELECT pg_advisory_xact_lock(%s)", [_AUDIT_CHAIN_LOCK])
        head = chain_head()
        prev_hash = head.event_hash if head is not None else GENESIS_HASH
        sequence = (head.sequence or 0) + 1 if head is not None else 1
        event_id = uuid.uuid4()
        created_at = timezone.now()
        event_hash = canonical_event_hash(
            sequence=sequence,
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


VERIFY_BATCH = 1000


def _recomputed_hash(event: AuditEvent, sequence: int) -> str:
    return canonical_event_hash(
        sequence=sequence,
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


def verify_audit_chain() -> tuple[int, str | None]:
    """Walk the chain from the genesis hash, recomputing every event's hash, a batch at a time.

    Returns the number of events verified and the id of the first event that fails, or None when the
    whole chain is intact: sequences run from 1 without a gap and no event is left outside it.
    """
    prev_hash, verified = GENESIS_HASH, 0
    with rls_transaction(SYSTEM_CONTEXT):
        outside = AuditEvent.objects.filter(sequence__isnull=True).values_list("id", flat=True).first()
        while batch := list(AuditEvent.objects.filter(sequence__gt=verified).order_by("sequence")[:VERIFY_BATCH]):
            for event in batch:
                expected = verified + 1
                intact = (
                    event.sequence == expected
                    and event.prev_hash == prev_hash
                    and event.event_hash == _recomputed_hash(event, expected)
                )
                if not intact:
                    return verified, str(event.id)
                verified, prev_hash = expected, event.event_hash
    return verified, str(outside) if outside is not None else None

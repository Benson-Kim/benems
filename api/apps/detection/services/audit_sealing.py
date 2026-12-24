"""Sign the audit chain in batches and ship each batch to write-once storage.

Each batch is signed and stored in the database first, then shipped, then marked shipped. A crash at
any point is repaired by the next run, which sends the same bytes under the same key.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from django.db import IntegrityError, transaction

from apps.detection.domain.audit_batch import (
    KEY_PREFIX,
    NO_PREVIOUS_MANIFEST,
    Manifest,
    broken_link,
    envelope,
    events_bytes,
    object_key,
)
from apps.detection.models import AuditSeal
from apps.detection.services.signing import ManifestSigner
from apps.platform.models import AuditEvent
from apps.platform.services.audit import GENESIS_HASH
from apps.platform.services.durable_store import DurableStore, StoredObjectDiffersError
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

RETENTION_YEARS = 7


class AuditSealingError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class ShippingSummary:
    batches: int
    events: int
    last_sequence: int


def retain_until(shipped_at: datetime) -> datetime:
    """Seven years of the longest possible length, so leap days never shorten the retention.

    Counted from shipping: the bucket refuses a shorter lock, so a batch delayed by an outage would
    otherwise never be accepted."""
    return shipped_at + timedelta(days=RETENTION_YEARS * 366)


def _event_line(event: AuditEvent) -> dict[str, Any]:
    line = {
        "id": str(event.id),
        "created_at": event.created_at.isoformat(),
        "actor_id": str(event.actor_id) if event.actor_id else None,
        "actor_role": event.actor_role,
        "action": event.action,
        "resource_type": event.resource_type,
        "resource_id": event.resource_id,
        "outcome": event.outcome,
        "policy_id": event.policy_id,
        "request_id": event.request_id,
        "ip_hash": event.ip_hash,
        "metadata": event.metadata,
        "sequence": event.sequence,
        "prev_hash": event.prev_hash,
        "event_hash": event.event_hash,
    }
    return line


def _events(first: int, last: int) -> list[dict[str, Any]]:
    rows = AuditEvent.objects.filter(sequence__gte=first, sequence__lte=last).order_by("sequence")
    return [_event_line(event) for event in rows]


def _seal_next(signer: ManifestSigner, *, lineage: int | None, now: datetime, batch_size: int) -> AuditSeal | None:
    with rls_transaction(SYSTEM_CONTEXT):
        previous = AuditSeal.objects.order_by("-batch_number").first()
        first = previous.last_sequence + 1 if previous else 1
        events = _events(first, first + batch_size - 1)
    if not events:
        return None
    prev_hash = previous.last_event_hash if previous else GENESIS_HASH
    problem = broken_link(events, prev_hash, first)
    if problem:
        raise AuditSealingError(f"The audit chain is broken and was not signed: {problem}.")
    manifest = Manifest(
        lineage=lineage or (previous.lineage if previous else 1),
        batch_number=previous.batch_number + 1 if previous else 1,
        first_sequence=first,
        last_sequence=events[-1]["sequence"],
        first_prev_hash=prev_hash,
        last_event_hash=events[-1]["event_hash"],
        events_sha256=hashlib.sha256(events_bytes(events)).hexdigest(),
        previous_manifest_sha256=previous.manifest_sha256 if previous else NO_PREVIOUS_MANIFEST,
        key_id=signer.key_id,
        sealed_at=now.isoformat(),
    )
    raw = manifest.to_bytes()
    signature = signer.sign(raw)
    try:
        with rls_transaction(SYSTEM_CONTEXT), transaction.atomic():
            return AuditSeal.objects.create(
                lineage=manifest.lineage,
                batch_number=manifest.batch_number,
                first_sequence=manifest.first_sequence,
                last_sequence=manifest.last_sequence,
                last_event_hash=manifest.last_event_hash,
                manifest_sha256=hashlib.sha256(raw).hexdigest(),
                envelope=envelope(raw, signature),
                created_at=now,
            )
    except IntegrityError:
        raise AuditSealingError("Another run is sealing the same events; run again later.") from None


def _sealed_body(seal: AuditSeal) -> bytes:
    with rls_transaction(SYSTEM_CONTEXT):
        body = events_bytes(_events(seal.first_sequence, seal.last_sequence))
    return seal.envelope.encode("ascii") + b"\n" + body


def _ship(seal: AuditSeal, store: DurableStore, now: datetime) -> None:
    store.put_once(object_key(seal.lineage, seal.batch_number), _sealed_body(seal), retain_until=retain_until(now))
    with rls_transaction(SYSTEM_CONTEXT):
        AuditSeal.objects.filter(pk=seal.pk, shipped_at__isnull=True).update(shipped_at=now)


def next_lineage(store: DurableStore) -> int:
    """One above every lineage already shipped. Used once after a restore."""
    shipped = (int(key.removeprefix(KEY_PREFIX).split("/", 1)[0]) for key in store.keys(KEY_PREFIX))
    return max(shipped, default=0) + 1


def _finish_pending(store: DurableStore, now: datetime, *, after_restore: bool) -> list[AuditSeal]:
    """Ship what an earlier run sealed but did not send.

    After a restore, a run without ``after_restore`` seals new events under a number that the lost
    database already used. Those seals can never be sent, so they are dropped and sealed again."""
    with rls_transaction(SYSTEM_CONTEXT):
        pending = list(AuditSeal.objects.filter(shipped_at__isnull=True).order_by("batch_number"))
    for position, seal in enumerate(pending):
        try:
            _ship(seal, store, now)
        except StoredObjectDiffersError:
            if not after_restore:
                raise
            with rls_transaction(SYSTEM_CONTEXT):
                AuditSeal.objects.filter(batch_number__gte=seal.batch_number, shipped_at__isnull=True).delete()
            return pending[:position]
    return pending


def ship_audit_batches(
    store: DurableStore, signer: ManifestSigner, *, now: datetime, batch_size: int = 1000, after_restore: bool = False
) -> ShippingSummary:
    """Ship every event recorded so far.

    ``after_restore`` starts a new lineage: the restored database is older than the newest shipped
    batch, so its next batch number is already taken by events that no longer exist here.
    """
    lineage = next_lineage(store) if after_restore else None
    shipped = _finish_pending(store, now, after_restore=after_restore)
    while seal := _seal_next(signer, lineage=lineage, now=now, batch_size=batch_size):
        _ship(seal, store, now)
        shipped.append(seal)
    return ShippingSummary(
        batches=len(shipped),
        events=sum(seal.last_sequence - seal.first_sequence + 1 for seal in shipped),
        last_sequence=shipped[-1].last_sequence if shipped else 0,
    )


__all__ = ["AuditSealingError", "ShippingSummary", "ship_audit_batches"]

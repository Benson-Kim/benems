"""Re-encrypt every stored secret under the newest key of its ring, so an older key can be retired."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass

from allauth.mfa.models import Authenticator
from django.db.models import Model, QuerySet

from apps.platform.models import SEALED_OUTBOX_FIELD, OutboxMessage
from apps.platform.services.audit import record_audit_event
from apps.platform.services.crypto import KeyRing, reseal
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

# The sealed field in each authenticator type's data; passkeys hold only public keys.
SEALED_AUTHENTICATOR_FIELDS = {Authenticator.Type.TOTP: "secret", Authenticator.Type.RECOVERY_CODES: "seed"}
RESEAL_BATCH = 200


@dataclass(frozen=True, slots=True)
class ResealSummary:
    authenticators: int
    outbox_messages: int


def _reseal_authenticator(authenticator: Authenticator) -> bool:
    field = SEALED_AUTHENTICATOR_FIELDS[Authenticator.Type(authenticator.type)]
    if field not in authenticator.data:
        return False
    authenticator.data = {**authenticator.data, field: reseal(authenticator.data[field], KeyRing.MFA)}
    authenticator.save(update_fields=["data"])
    return True


def _reseal_message(message: OutboxMessage) -> bool:
    sealed = reseal(message.payload[SEALED_OUTBOX_FIELD], KeyRing.OUTBOX)
    message.payload = {**message.payload, SEALED_OUTBOX_FIELD: sealed}
    message.save(update_fields=["payload"])
    return True


def _in_batches[M: Model](rows: QuerySet[M], reseal_row: Callable[[M], bool]) -> int:
    """Each batch commits on its own, so sign-ins and mail wait for a few rows and never for all of them."""
    done = 0
    last: int | uuid.UUID | None = None
    while True:
        with rls_transaction(SYSTEM_CONTEXT):
            remaining = rows.filter(pk__gt=last) if last is not None else rows
            batch = list(remaining.select_for_update().order_by("pk")[:RESEAL_BATCH])
            done += sum(reseal_row(row) for row in batch)
        if len(batch) < RESEAL_BATCH:
            return done
        last = batch[-1].pk


def reseal_stored_secrets() -> ResealSummary:
    """Safe to run again, also after a failure part-way: values already under the newest key are
    re-encrypted under it once more."""
    summary = ResealSummary(
        authenticators=_in_batches(
            Authenticator.objects.filter(type__in=list(SEALED_AUTHENTICATOR_FIELDS)), _reseal_authenticator
        ),
        outbox_messages=_in_batches(
            OutboxMessage.objects.filter(status=OutboxMessage.Status.PENDING, payload__has_key=SEALED_OUTBOX_FIELD),
            _reseal_message,
        ),
    )
    record_audit_event(
        action="secrets.reseal",
        resource_type="encryption_key",
        outcome="success",
        actor_role="system",
        metadata=asdict(summary),
    )
    return summary

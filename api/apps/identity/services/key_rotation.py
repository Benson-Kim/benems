"""Re-encrypt every stored secret under the newest MFA encryption key, so an older key can be retired."""

from __future__ import annotations

from dataclasses import dataclass

from allauth.mfa.models import Authenticator

from apps.platform.models import OutboxMessage
from apps.platform.services.crypto import reseal
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

# The sealed field in each authenticator type's data; passkeys hold only public keys.
SEALED_AUTHENTICATOR_FIELDS = {Authenticator.Type.TOTP: "secret", Authenticator.Type.RECOVERY_CODES: "seed"}
SEALED_OUTBOX_FIELD = "sealed_token"


@dataclass(frozen=True, slots=True)
class ResealSummary:
    authenticators: int
    outbox_messages: int


def reseal_stored_secrets() -> ResealSummary:
    """Safe to run again: values already under the newest key are re-encrypted under it once more."""
    authenticators = messages = 0
    with rls_transaction(SYSTEM_CONTEXT):
        for authenticator in Authenticator.objects.select_for_update().filter(
            type__in=list(SEALED_AUTHENTICATOR_FIELDS)
        ):
            field = SEALED_AUTHENTICATOR_FIELDS[authenticator.type]
            if field in authenticator.data:
                authenticator.data = {**authenticator.data, field: reseal(authenticator.data[field])}
                authenticator.save(update_fields=["data"])
                authenticators += 1
        for message in OutboxMessage.objects.select_for_update().filter(payload__has_key=SEALED_OUTBOX_FIELD):
            message.payload = {**message.payload, SEALED_OUTBOX_FIELD: reseal(message.payload[SEALED_OUTBOX_FIELD])}
            message.save(update_fields=["payload"])
            messages += 1
    return ResealSummary(authenticators=authenticators, outbox_messages=messages)

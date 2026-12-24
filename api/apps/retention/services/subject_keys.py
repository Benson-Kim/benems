"""Text encrypted under a key that belongs to one person, for records that can never be updated."""

from __future__ import annotations

import uuid
from datetime import datetime

from cryptography.fernet import Fernet

from apps.identity.services.key_rotation import in_batches
from apps.platform.domain.errors import ConflictError
from apps.platform.services.crypto import KeyRing, reseal, seal, unseal
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.retention.models import SubjectKey


class SubjectTextSealer:
    def seal(self, subject_kind: str, subject_id: uuid.UUID, plaintext: str) -> str:
        with rls_transaction(SYSTEM_CONTEXT):
            SubjectKey.objects.bulk_create(
                [
                    SubjectKey(
                        subject_kind=subject_kind,
                        subject_id=subject_id,
                        sealed_key=seal(Fernet.generate_key().decode("ascii"), KeyRing.MFA),
                    )
                ],
                ignore_conflicts=True,
            )
            # Locked, so an erasure cannot destroy the key between this check and the caller storing the text.
            key = SubjectKey.objects.select_for_update().get(subject_kind=subject_kind, subject_id=subject_id)
        if key.destroyed_at is not None:
            raise ConflictError("This person's data has been erased; nothing more can be recorded about them.")
        return Fernet(unseal(key.sealed_key, KeyRing.MFA)).encrypt(plaintext.encode("utf-8")).decode("ascii")

    def unseal(self, subject_kind: str, subject_id: uuid.UUID, token: str) -> str | None:
        """None once the person's data has been erased."""
        with rls_transaction(SYSTEM_CONTEXT):
            key = SubjectKey.objects.filter(subject_kind=subject_kind, subject_id=subject_id).first()
        if key is None or key.destroyed_at is not None:
            return None
        return Fernet(unseal(key.sealed_key, KeyRing.MFA)).decrypt(token.encode("ascii")).decode("utf-8")


def destroy_subject_key(subject_kind: str, subject_id: uuid.UUID, *, now: datetime) -> bool:
    """Leaves a destroyed row behind even when there was no key, so none can be created later.

    Each erasure moves the time forward, which is how a replay tells which erasures this copy has."""
    with rls_transaction(SYSTEM_CONTEXT):
        SubjectKey.objects.bulk_create(
            [SubjectKey(subject_kind=subject_kind, subject_id=subject_id, destroyed_at=now)], ignore_conflicts=True
        )
        key = SubjectKey.objects.select_for_update().get(subject_kind=subject_kind, subject_id=subject_id)
        had_key = key.destroyed_at is None
        key.sealed_key = ""
        key.destroyed_at = max(now, key.destroyed_at or now)
        key.save(update_fields=["sealed_key", "destroyed_at"])
        return had_key


def _reseal(key: SubjectKey) -> bool:
    key.sealed_key = reseal(key.sealed_key, KeyRing.MFA)
    key.save(update_fields=["sealed_key"])
    return True


def reseal_subject_keys() -> int:
    return in_batches(SubjectKey.objects.filter(destroyed_at__isnull=True), _reseal)

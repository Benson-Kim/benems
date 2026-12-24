"""Text encrypted under a key that belongs to one person, for records that can never be updated."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime

from cryptography.fernet import Fernet

from apps.identity.services.key_rotation import in_batches
from apps.platform.domain.errors import ConflictError
from apps.platform.services.crypto import KeyRing, reseal, seal, unseal
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.retention.models import SubjectKey

_ERASED = "This person's data has been erased; nothing more can be recorded about them."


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
            raise ConflictError(_ERASED)
        return Fernet(unseal(key.sealed_key, KeyRing.MFA)).encrypt(plaintext.encode("utf-8")).decode("ascii")

    def unseal(self, subject_kind: str, subject_id: uuid.UUID, token: str) -> str | None:
        """None once the person's data has been erased."""
        return self.unseal_each(subject_kind, [(subject_id, token)])[0]

    def unseal_each(self, subject_kind: str, sealed: Sequence[tuple[uuid.UUID, str]]) -> list[str | None]:
        """The text of each (person, token) in turn. The keys are read once, however many texts there are."""
        if not sealed:
            return []
        people = {subject_id for subject_id, _ in sealed}
        with rls_transaction(SYSTEM_CONTEXT):
            keys = SubjectKey.objects.filter(
                subject_kind=subject_kind, subject_id__in=people, destroyed_at__isnull=True
            )
            ciphers = {key.subject_id: Fernet(unseal(key.sealed_key, KeyRing.MFA)) for key in keys}
        return [
            ciphers[subject_id].decrypt(token.encode("ascii")).decode("utf-8") if subject_id in ciphers else None
            for subject_id, token in sealed
        ]


def refuse_if_erased(subject_kind: str, subject_id: uuid.UUID) -> None:
    """For writes that seal no text. Call it holding the person's own record, which an erasure locks first."""
    with rls_transaction(SYSTEM_CONTEXT):
        if SubjectKey.objects.filter(
            subject_kind=subject_kind, subject_id=subject_id, destroyed_at__isnull=False
        ).exists():
            raise ConflictError(_ERASED)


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

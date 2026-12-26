"""A person's backup of their message history keys. The server stores it and cannot open it."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from apps.identity.models import AppUser
from apps.messaging.domain.chat_rules import KdfProfile
from apps.messaging.models import EncryptedKeyVault
from apps.messaging.services.chat.access import reading, writing
from apps.platform.domain.errors import ConflictError, NotFoundError


@dataclass(frozen=True, slots=True)
class SealedKeys:
    kdf_profile: KdfProfile
    salt: bytes
    nonce: bytes
    ciphertext: bytes
    key_commit_tag: bytes


def store_vault(actor: AppUser, sealed: SealedKeys, expected_version: int, *, now: datetime) -> EncryptedKeyVault:
    """``expected_version`` is 0 for the first backup, so one device never replaces what another just saved."""
    with writing(actor, now, alone=True) as caller:
        decision = caller.decision()
        with caller.elevated():
            vault = EncryptedKeyVault.objects.filter(user=actor).first()
            if (vault.version if vault else 0) != expected_version:
                raise ConflictError("Another device changed the backup. Load it again first.")
            vault = vault or EncryptedKeyVault(user=caller.user, version=0)
            vault.kdf_profile = sealed.kdf_profile.value
            vault.salt = sealed.salt
            vault.nonce = sealed.nonce
            vault.ciphertext = sealed.ciphertext
            vault.key_commit_tag = sealed.key_commit_tag
            vault.version += 1
            vault.updated_at = now
            vault.save()
        caller.record("chat_vault.store", "chat_vault", actor.pk, decision, version=vault.version)
    return vault


def read_vault(actor: AppUser, *, now: datetime) -> EncryptedKeyVault:
    with reading(actor, now) as caller:
        decision = caller.decision()
        vault = EncryptedKeyVault.objects.filter(user=actor).first()
        if vault is None:
            raise NotFoundError("You have no backup.")
        caller.record("chat_vault.read", "chat_vault", actor.pk, decision, version=vault.version)
    return vault


def delete_vault(actor: AppUser, *, now: datetime) -> None:
    with writing(actor, now, alone=True) as caller:
        decision = caller.decision()
        with caller.elevated():
            if not EncryptedKeyVault.objects.filter(user=actor).delete()[0]:
                raise NotFoundError("You have no backup.")
        caller.record("chat_vault.delete", "chat_vault", actor.pk, decision)

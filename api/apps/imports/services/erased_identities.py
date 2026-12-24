"""Keeping an erased person out after a restore from a backup that never knew the import they came from."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping
from datetime import datetime

from apps.imports.models import SourceIdentity
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

_FIELDS = ("kind", "source", "key_digest")


def identities_of(target_id: uuid.UUID) -> list[dict[str, str]]:
    with rls_transaction(SYSTEM_CONTEXT):
        return list(SourceIdentity.objects.filter(target_id=target_id).order_by("pk").values(*_FIELDS))


def remember_erased(target_id: uuid.UUID, identities: Iterable[Mapping[str, str]], *, now: datetime) -> None:
    with rls_transaction(SYSTEM_CONTEXT):
        SourceIdentity.objects.bulk_create(
            [
                SourceIdentity(
                    **{name: item[name] for name in _FIELDS}, target_id=target_id, erased=True, created_at=now
                )
                for item in identities
            ],
            ignore_conflicts=True,
        )

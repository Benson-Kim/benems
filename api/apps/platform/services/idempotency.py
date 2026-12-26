"""Idempotency-Key replay: the same key and request returns the stored response; a different request is refused."""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from django.db import IntegrityError, transaction
from django.db.models import QuerySet
from django.utils import timezone

from apps.platform.domain.errors import IdempotencyConflictError, ValidationError
from apps.platform.models import IdempotencyRecord

DEFAULT_TTL = timedelta(hours=24)
MAX_KEY_LENGTH = 128


@dataclass(frozen=True, slots=True)
class Access:
    """Who made a request, and the access they had. An answer is repeated only to the same access."""

    actor_id: uuid.UUID | None
    active_grant_id: uuid.UUID | None = None
    authorization_revision: int = 1


def compute_request_hash(
    method: str,
    path: str,
    body: Mapping[str, Any] | list[Any] | str | bytes | None,
    access: Access,
) -> str:
    if isinstance(body, bytes):
        payload = body
    elif isinstance(body, str):
        payload = body.encode("utf-8")
    else:
        payload = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    digest = hashlib.sha256(f"{access.active_grant_id}\n{access.authorization_revision}\n".encode("ascii"))
    digest.update(method.upper().encode("ascii"))
    digest.update(b"\n")
    digest.update(path.encode("utf-8"))
    digest.update(b"\n")
    digest.update(payload)
    return digest.hexdigest()


def clean_idempotency_key(key: str) -> str:
    cleaned = key.strip()
    if not cleaned or len(cleaned) > MAX_KEY_LENGTH or not cleaned.isprintable():
        raise ValidationError(
            "Idempotency-Key must be 1 to 128 printable characters.", details={"header": "Idempotency-Key"}
        )
    return cleaned


def _records_of(access: Access) -> QuerySet[IdempotencyRecord]:
    return IdempotencyRecord.objects.filter(
        actor_id=access.actor_id,
        active_grant_id=access.active_grant_id,
        authorization_revision=access.authorization_revision,
    )


def lookup_idempotency(
    *, access: Access, key: str, method: str, path: str, request_hash: str
) -> IdempotencyRecord | None:
    """Return the stored record for a replay, None for a new key, or raise if the key was used differently.

    Call inside the caller's rls_transaction so the lookup only sees the actor's own records.
    """
    record = (
        _records_of(access)
        .filter(
            key=clean_idempotency_key(key),
            method=method.upper(),
            path=path,
            expires_at__gt=timezone.now(),
        )
        .order_by("-created_at")
        .first()
    )
    if record is None:
        return None
    if record.request_hash != request_hash:
        raise IdempotencyConflictError()
    return record


def store_idempotency(
    *,
    access: Access,
    key: str,
    method: str,
    path: str,
    request_hash: str,
    status_code: int,
    response_body: Mapping[str, Any] | list[Any],
    etag: str = "",
    ttl: timedelta = DEFAULT_TTL,
) -> tuple[IdempotencyRecord, bool]:
    """Store the response for this key; returns (record, created).

    created is False when a concurrent request with the same payload stored first: the caller then
    rolls back its own work and replays that record. A different payload raises a conflict.
    """
    cleaned_key = clean_idempotency_key(key)
    now = timezone.now()
    # An expired record gives up its key but is not deleted: a legal hold may cover it, which only the purge checks.
    _records_of(access).filter(key=cleaned_key, method=method.upper(), path=path, expires_at__lte=now).update(
        key=f"expired:{uuid.uuid4()}"
    )
    try:
        # Savepoint, so a unique-key race does not abort the caller's transaction.
        with transaction.atomic():
            record = IdempotencyRecord.objects.create(
                actor_id=access.actor_id,
                active_grant_id=access.active_grant_id,
                authorization_revision=access.authorization_revision,
                key=cleaned_key,
                method=method.upper(),
                path=path,
                request_hash=request_hash,
                status_code=status_code,
                response_body=response_body,
                etag=etag,
                created_at=now,
                expires_at=now + ttl,
            )
        return record, True
    except IntegrityError:
        existing = _records_of(access).filter(key=cleaned_key, method=method.upper(), path=path).first()
        if existing is None or existing.request_hash != request_hash:
            raise IdempotencyConflictError() from None
        return existing, False

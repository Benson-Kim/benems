"""Opening a document: a single-use token first, then the file, with access checked both times."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.utils import timezone

from apps.documents.domain.errors import DownloadRefusedError
from apps.documents.models import Document, DownloadToken
from apps.documents.services.access import find_document
from apps.identity.models import AppUser
from apps.identity.services.authorization import acting_role
from apps.identity.services.compartments import in_own_compartment
from apps.platform.domain.errors import ConflictError, NotFoundError, RateLimitError
from apps.platform.services.audit import record_audit_event
from apps.platform.services.ratelimit import check_rate_limit
from apps.platform.services.rls import SYSTEM_CONTEXT, actor_context_for_user, rls_transaction
from apps.platform.services.sensitive_reads import guard_sensitive_read

TOKEN_LIFETIME = timedelta(seconds=60)
TOKENS_PER_HOUR = 300
REFUSALS_PER_HOUR = 60


@dataclass(frozen=True, slots=True)
class IssuedToken:
    token: str
    expires_at: datetime


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


@in_own_compartment
def issue_token(
    actor: AppUser, session_key_hash: str, document_id: uuid.UUID, *, now: datetime | None = None
) -> IssuedToken:
    now = now or timezone.now()
    document, _ = find_document(actor, document_id, now)
    if document.status != Document.Status.AVAILABLE:
        raise ConflictError("This document is not ready to open.")
    if not check_rate_limit(f"document-token:{actor.pk}", TOKENS_PER_HOUR, 3600):
        raise RateLimitError("Too many downloads. Try again later.")
    token = secrets.token_urlsafe(32)
    ctx = actor_context_for_user(actor)
    if ctx is None:
        raise NotFoundError("Document not found.")
    with rls_transaction(ctx):
        DownloadToken.objects.create(
            token_hash=_digest(token),
            actor=actor,
            session_key_hash=session_key_hash,
            document=document,
            created_at=now,
            expires_at=now + TOKEN_LIFETIME,
        )
    return IssuedToken(token, now + TOKEN_LIFETIME)


def _consume(actor: AppUser, session_key_hash: str, document_id: uuid.UUID, token: str, now: datetime) -> bool:
    """One conditional update, so of two simultaneous uses exactly one can win."""
    ctx = actor_context_for_user(actor)
    if ctx is None:
        return False
    with rls_transaction(ctx):
        used = DownloadToken.objects.filter(
            token_hash=_digest(token),
            actor_id=actor.pk,
            session_key_hash=session_key_hash,
            document_id=document_id,
            consumed_at__isnull=True,
            expires_at__gt=now,
        ).update(consumed_at=now)
    return used == 1


def _refuse(actor: AppUser, document_id: uuid.UUID) -> DownloadRefusedError:
    if not check_rate_limit(f"document-refused:{actor.pk}", REFUSALS_PER_HOUR, 3600):
        raise RateLimitError("Too many refused downloads. Try again later.")
    record_audit_event(
        action="document.download",
        resource_type="document",
        resource_id=str(document_id),
        outcome="denied",
        actor_id=actor.pk,
    )
    return DownloadRefusedError()


def _open(actor: AppUser, session_key_hash: str, document_id: uuid.UUID, token: str, now: datetime) -> Document | None:
    """Uses the token and records the download, or None when it is refused. The document is locked before its
    token, in the order an erasure takes them, so it is either opened first or already gone."""
    held = Document.objects.select_for_update(of=("self",)).filter(pk=document_id).first()
    if not _consume(actor, session_key_hash, document_id, token, now) or held is None:
        return None
    try:
        document, decision = find_document(actor, document_id, now)
    except NotFoundError:
        return None
    if document.status != Document.Status.AVAILABLE or not document.output_key:
        return None
    guard_sensitive_read(actor_id=actor.pk, resource_type="document", record_ids=[document.pk], now=now)
    record_audit_event(
        action="document.download",
        resource_type="document",
        resource_id=str(document.pk),
        outcome="success",
        actor_id=actor.pk,
        actor_role=acting_role(decision),
        policy_id=decision.policy_id,
        metadata={"purpose": document.purpose},
    )
    return document


@in_own_compartment
def redeem_token(
    actor: AppUser, session_key_hash: str, document_id: uuid.UUID, token: str, *, now: datetime | None = None
) -> Document:
    now = now or timezone.now()
    with rls_transaction(SYSTEM_CONTEXT):
        opened = _open(actor, session_key_hash, document_id, token, now)
    # Refused only after the transaction, so the token stays used up.
    if opened is None:
        raise _refuse(actor, document_id)
    return opened


@in_own_compartment
def require_still_open(actor: AppUser, document: Document, *, now: datetime | None = None) -> None:
    """Call right before the first byte is sent. Whoever the file is about may have taken their consent back since
    the token was used."""
    try:
        find_document(actor, document.pk, now or timezone.now())
    except NotFoundError:
        raise _refuse(actor, document.pk) from None

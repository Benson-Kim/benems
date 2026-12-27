"""Encrypted files of a room. The server sees their size and digest and nothing else about them."""

from __future__ import annotations

import hashlib
import secrets
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.utils import timezone

from apps.documents.services.uploads import UPLOAD_SECONDS, Readable
from apps.filestore.responses import FileStoreUnavailableError
from apps.filestore.storage import (
    CHUNK_BYTES,
    OPAQUE,
    Area,
    ObjectStorage,
    StorageError,
    StoredObject,
    new_key,
    object_storage,
)
from apps.identity.models import AppUser
from apps.messaging.domain import chat_rules as rules
from apps.messaging.domain.chat_rules import AttachmentStatus
from apps.messaging.domain.errors import DownloadUsedError
from apps.messaging.models import ChatAttachment, ChatAttachmentToken
from apps.messaging.services.chat.access import ChatCaller, reading, writing
from apps.platform.domain.errors import ConflictError, NotFoundError, RateLimitError, ValidationError
from apps.platform.services.lock_order import LockRank, assert_lock_rank
from apps.platform.services.ratelimit import check_rate_limit
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

NOT_FOUND = "File not found."
TOKENS_PER_HOUR = 600
# Shorter than the time after which another upload may take over.
UPLOAD_TAKES_OVER = timedelta(seconds=2 * UPLOAD_SECONDS)


@dataclass(frozen=True, slots=True)
class IssuedToken:
    token: str
    expires_at: datetime


def register_attachment(actor: AppUser, room_id: uuid.UUID, size: int, sha256: str, *, now: datetime) -> ChatAttachment:
    with writing(actor, now) as caller:
        caller.membership(room_id)
        with caller.elevated():
            return ChatAttachment.objects.create(
                room_id=room_id, uploaded_by=caller.user, ciphertext_size=size, ciphertext_sha256=sha256, created_at=now
            )


def _find(caller: ChatCaller, attachment_id: uuid.UUID) -> ChatAttachment:
    found = ChatAttachment.objects.filter(pk=attachment_id, room__in=caller.memberships().values("room_id")).first()
    if found is None:
        raise NotFoundError(NOT_FOUND)
    return found


def _lock(attachment_id: uuid.UUID) -> ChatAttachment:
    assert_lock_rank(LockRank.DOMAIN_AGGREGATE, "chat attachments", step=1, names=[attachment_id])
    return ChatAttachment.objects.select_for_update().get(pk=attachment_id)


def _start(actor: AppUser, attachment_id: uuid.UUID, size: int, now: datetime) -> ChatAttachment:
    with writing(actor, now) as caller:
        caller.decision()
        _find(caller, attachment_id)
        with caller.elevated():
            attachment = _lock(attachment_id)
            if attachment.uploaded_by_id != actor.pk:
                raise NotFoundError(NOT_FOUND)
            if size != attachment.ciphertext_size:
                raise ValidationError("The file does not have the size it was announced with.")
            started = attachment.upload_started_at
            is_waiting = attachment.status == AttachmentStatus.AWAITING_UPLOAD
            is_stuck = (
                attachment.status == AttachmentStatus.UPLOADING
                and started is not None
                and started <= now - UPLOAD_TAKES_OVER
            )
            if not is_waiting and not is_stuck:
                raise ConflictError("This file was already sent, or is being sent.")
            if attachment.object_key:
                attachment.let_go(now + UPLOAD_TAKES_OVER)
            attachment.status = AttachmentStatus.UPLOADING.value
            attachment.object_key = new_key(Area.E2EE)
            attachment.upload_token = uuid.uuid4()
            attachment.upload_started_at = now
            attachment.save(update_fields=["status", "object_key", "upload_token", "upload_started_at"])
            return attachment


def _checked(body: Readable, expected: int, clock: Callable[[], float]) -> Iterator[bytes]:
    deadline = clock() + UPLOAD_SECONDS
    received = 0
    while received <= expected and (chunk := body.read(CHUNK_BYTES)):
        if clock() > deadline:
            raise ValidationError("The upload took too long. Try again on a faster connection.")
        received += len(chunk)
        yield chunk
    if received != expected:
        raise ValidationError("The file did not arrive complete.")


def _finish(actor: AppUser, upload: ChatAttachment, stored: StoredObject, now: datetime) -> ChatAttachment:
    if stored.sha256 != upload.ciphertext_sha256:
        raise ValidationError("The file changed on its way. Send it again.")
    # Access may have ended while the file was arriving.
    with writing(actor, now) as caller:
        _find(caller, upload.pk)
        with caller.elevated():
            attachment = _lock(upload.pk)
            if attachment.upload_token != upload.upload_token:
                raise ConflictError("Another upload of this file took over.")
            attachment.status = AttachmentStatus.STORED.value
            attachment.stored_at = now
            attachment.upload_token = None
            attachment.save(update_fields=["status", "stored_at", "upload_token"])
            return attachment


def _abandon(upload: ChatAttachment, now: datetime) -> None:
    with rls_transaction(SYSTEM_CONTEXT):
        attachment = _lock(upload.pk)
        if attachment.upload_token == upload.upload_token:
            attachment.let_go(now)
            attachment.status = AttachmentStatus.AWAITING_UPLOAD.value
            attachment.object_key = ""
            attachment.upload_token = None
            attachment.save(update_fields=["status", "object_key", "upload_token"])


def receive_bytes(
    actor: AppUser,
    attachment_id: uuid.UUID,
    body: Readable,
    size: int,
    *,
    storage: ObjectStorage | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> ChatAttachment:
    """No transaction stays open while bytes arrive."""
    upload = _start(actor, attachment_id, size, timezone.now())
    try:
        stored = (storage or object_storage()).put(upload.object_key, _checked(body, size, clock), OPAQUE)
        return _finish(actor, upload, stored, timezone.now())
    except StorageError as error:
        _abandon(upload, timezone.now())
        raise FileStoreUnavailableError from error
    except BaseException:
        _abandon(upload, timezone.now())
        raise


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def issue_token(actor: AppUser, session_key_hash: str, attachment_id: uuid.UUID, *, now: datetime) -> IssuedToken:
    if not check_rate_limit(f"chat-file-token:{actor.pk}", TOKENS_PER_HOUR, 3600):
        raise RateLimitError("Too many files. Try again later.")
    token = secrets.token_urlsafe(32)
    expires_at = now + timedelta(seconds=rules.TOKEN_SECONDS)
    with writing(actor, now) as caller:
        caller.decision()
        attachment = _find(caller, attachment_id)
        if attachment.status != AttachmentStatus.STORED:
            raise ConflictError("This file is not available.")
        with caller.elevated():
            ChatAttachmentToken.objects.create(
                token_hash=_digest(token),
                attachment=attachment,
                actor=caller.user,
                session_key_hash=session_key_hash,
                created_at=now,
                expires_at=expires_at,
            )
    return IssuedToken(token, expires_at)


def redeem_token(
    actor: AppUser, session_key_hash: str, attachment_id: uuid.UUID, token: str, *, now: datetime
) -> ChatAttachment:
    """One conditional update, so of two simultaneous uses exactly one can win. A refusal leaves the token used."""
    with reading(actor, now) as caller:
        caller.decision()
        with caller.elevated():
            used = ChatAttachmentToken.objects.filter(
                token_hash=_digest(token),
                attachment=attachment_id,
                actor=actor,
                session_key_hash=session_key_hash,
                consumed_at__isnull=True,
                expires_at__gt=now,
            ).update(consumed_at=now)
        attachment = ChatAttachment.objects.filter(
            pk=attachment_id, room__in=caller.memberships().values("room_id"), status=AttachmentStatus.STORED.value
        ).first()
    if used != 1 or attachment is None:
        raise DownloadUsedError
    return attachment


def clear_attachments(now: datetime) -> int:
    """Removes files no message ever sent, and tokens that ran out. Call with system rights."""
    ChatAttachmentToken.objects.filter(expires_at__lte=now).delete()
    assert_lock_rank(LockRank.DOMAIN_AGGREGATE, "chat attachments", step=1)
    forgotten = (
        ChatAttachment.objects.filter(sent_at__isnull=True, created_at__lte=now - rules.UNSENT_ATTACHMENT_LIFE)
        .exclude(status=AttachmentStatus.REMOVED.value)
        .order_by("pk")
        .select_for_update(skip_locked=True)[:200]
    )
    return sum(discard(attachment, now) for attachment in forgotten)


def discard(attachment: ChatAttachment, now: datetime) -> bool:
    if attachment.object_key:
        attachment.let_go(now)
    attachment.status = AttachmentStatus.REMOVED.value
    attachment.object_key = ""
    attachment.save(update_fields=["status", "object_key"])
    return True

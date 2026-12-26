"""Registering a document and receiving its file. No database transaction stays open while bytes arrive."""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Callable, Iterator
from datetime import datetime
from typing import Protocol

from django.utils import timezone

from apps.beneficiaries.services.sealed_text import SUBJECT_KIND
from apps.documents.domain.errors import (
    FileTooLargeError,
    IncompleteUploadError,
    LengthRequiredError,
    UnsupportedFileError,
    UploadConflictError,
)
from apps.documents.domain.filenames import clean_stem
from apps.documents.domain.kinds import MAX_UPLOAD_BYTES, SNIFF_BYTES, sniff
from apps.documents.models import Document
from apps.documents.services.access import Place, authorize_document, authorize_place, find_document
from apps.documents.services.subjects import hold_graduate, hold_subject, resolve_subject
from apps.filestore.responses import FileStoreUnavailableError
from apps.filestore.storage import CHUNK_BYTES, OPAQUE, ObjectStorage, StorageError, StoredObject, object_storage
from apps.identity.domain.roles import ScopeType
from apps.identity.models import AppUser
from apps.identity.services.authorization import acting_role
from apps.identity.services.compartments import in_own_compartment
from apps.platform.domain.errors import ConflictError, NotFoundError
from apps.platform.services.audit import record_audit_event
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.retention.services.subject_keys import refuse_if_erased

logger = logging.getLogger(__name__)

# Shorter than the time after which another upload may take over.
UPLOAD_SECONDS = 300


class Readable(Protocol):
    def read(self, size: int, /) -> bytes: ...


@in_own_compartment
def register_document(actor: AppUser, place: Place, file_name: str, *, now: datetime | None = None) -> Document:
    now = now or timezone.now()
    scope, decision = authorize_place(actor, place, now)
    with rls_transaction(SYSTEM_CONTEXT):
        if place.subject_id is not None:
            hold_subject(place.subject_type, place.subject_id)
            if resolve_subject(place.subject_type, place.subject_id) != scope:
                raise ConflictError("The record has just changed. Try again.")
        elif scope.scope_type is ScopeType.GRADUATE and scope.scope_id is not None:
            # Their scope outlasts them, so an erasure that ran first is asked about while this holds it off.
            hold_graduate(scope.scope_id)
            refuse_if_erased(SUBJECT_KIND, scope.scope_id)
        document = Document.objects.create(
            status=Document.Status.AWAITING_UPLOAD,
            purpose=place.purpose.value,
            subject_type=place.subject_type,
            subject_id=place.subject_id,
            scope_type=scope.scope_type.value,
            scope_id=scope.scope_id,
            file_name=clean_stem(file_name),
            created_by=actor,
            created_at=now,
        )
        record_audit_event(
            action="document.register",
            resource_type="document",
            resource_id=str(document.pk),
            outcome="success",
            actor_id=actor.pk,
            actor_role=acting_role(decision),
            policy_id=decision.policy_id,
            metadata={"purpose": document.purpose},
        )
    return document


def declared_size(header: str) -> int:
    """The upload's size from its Content-Length, checked before a single byte is read."""
    if not header.isascii() or not header.isdigit():
        raise LengthRequiredError
    size = int(header) if len(header) <= len(str(MAX_UPLOAD_BYTES)) else MAX_UPLOAD_BYTES + 1
    if size == 0:
        raise IncompleteUploadError("The file is empty.")
    if size > MAX_UPLOAD_BYTES:
        raise FileTooLargeError
    return size


def _checked_chunks(body: Readable, expected: int, clock: Callable[[], float]) -> Iterator[bytes]:
    deadline = clock() + UPLOAD_SECONDS
    head = b""
    while len(head) < min(SNIFF_BYTES, expected) and (data := body.read(CHUNK_BYTES)):
        head += data
    if sniff(head) is None:
        raise UnsupportedFileError
    received = len(head)
    yield head
    while received <= expected and (chunk := body.read(CHUNK_BYTES)):
        if clock() > deadline:
            raise IncompleteUploadError("The upload took too long. Try again on a faster connection.")
        received += len(chunk)
        yield chunk
    if received != expected:
        raise IncompleteUploadError


def _start(actor: AppUser, document_id: uuid.UUID, now: datetime) -> Document:
    find_document(actor, document_id, now)
    with rls_transaction(SYSTEM_CONTEXT):
        document = Document.objects.select_for_update().filter(pk=document_id).first()
        if document is None:
            raise NotFoundError("Document not found.")
        if not document.can_start_upload(now):
            raise UploadConflictError
        document.start_upload(now)
    return document


def _abandon(upload: Document, now: datetime) -> None:
    with rls_transaction(SYSTEM_CONTEXT):
        current = Document.objects.select_for_update().filter(pk=upload.pk).first()
        if current is not None and current.upload_token == upload.upload_token:
            current.abandon_upload(now)
        elif current is None or current.quarantine_key != upload.quarantine_key:
            # The key is still in use when the upload was accepted and only the reply to that was lost.
            upload.let_go(upload.quarantine_key, now)


def _finish(actor: AppUser, upload: Document, stored: StoredObject, now: datetime) -> Document:
    # Access may have ended while the file was arriving.
    decision = authorize_document(actor, upload, now)
    with rls_transaction(SYSTEM_CONTEXT):
        document = Document.objects.select_for_update().filter(pk=upload.pk, upload_token=upload.upload_token).first()
        if document is None:
            raise UploadConflictError
        document.accept_upload(stored, now)
        record_audit_event(
            action="document.upload",
            resource_type="document",
            resource_id=str(document.pk),
            outcome="success",
            actor_id=actor.pk,
            actor_role=acting_role(decision),
            policy_id=decision.policy_id,
            metadata={"size": stored.size},
        )
    return document


@in_own_compartment
def receive_file(
    actor: AppUser,
    document_id: uuid.UUID,
    body: Readable,
    size: int,
    *,
    storage: ObjectStorage | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> Document:
    upload = _start(actor, document_id, timezone.now())
    try:
        chunks = _checked_chunks(body, size, clock)
        stored = (storage or object_storage()).put(upload.quarantine_key, chunks, OPAQUE)
        return _finish(actor, upload, stored, timezone.now())
    except StorageError as exc:
        _abandon(upload, timezone.now())
        raise FileStoreUnavailableError from exc
    except BaseException:
        _abandon(upload, timezone.now())
        raise

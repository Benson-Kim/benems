"""Opening the files of a reported message, checking them, and storing them apart from everything else.

A file is open only in this process's memory: nothing is written to a disk. What it holds is evidence, so a dangerous
file is kept and marked, never cleaned or rebuilt.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import io
import logging
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from django.utils import timezone

from apps.documents.services.scanning import MalwareScanner, ScannerUnavailableError, malware_scanner
from apps.filestore.storage import (
    CHUNK_BYTES,
    OPAQUE,
    ObjectMissingError,
    ObjectStorage,
    StorageError,
    object_storage,
)
from apps.identity.models import AppUser
from apps.messaging.domain import chat_rules as rules
from apps.messaging.domain.chat_rules import ScanVerdict
from apps.messaging.domain.franking import same
from apps.messaging.models import ChatReportEvidence
from apps.messaging.services.chat.access import reading
from apps.messaging.services.chat.reports import REPORT, find_report, open_transcript
from apps.platform.domain.errors import ConflictError, NotFoundError
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class _Opened:
    verdict: ScanVerdict
    size: int | None = None


def _read(storage: ObjectStorage, key: str) -> bytes:
    with storage.open(key) as source:
        data = source.read(rules.MAX_STORED_ATTACHMENT + 1)
    if len(data) > rules.MAX_STORED_ATTACHMENT:
        raise ValueError("The stored file is too large.")
    return data


def decrypt_as_revealed(ciphertext: bytes, manifest: dict[str, Any]) -> bytes:
    """The file, when both digests in the reported message match it. Raises ValueError otherwise."""
    if not same(hashlib.sha256(ciphertext).hexdigest().encode(), str(manifest["ciphertext_sha256"]).encode()):
        raise ValueError("The stored file is not the one the message carried.")
    try:
        key = base64.b64decode(manifest["file_key_b64"], validate=True)
        nonce = base64.b64decode(manifest["file_iv_b64"], validate=True)
        if len(key) != 32 or len(nonce) != 12:
            raise ValueError("The file key is not valid.")
        plaintext = AESGCM(key).decrypt(nonce, ciphertext, None)
    except (InvalidTag, binascii.Error) as error:
        raise ValueError("The file does not open with the revealed key.") from error
    if not same(hashlib.sha256(plaintext).hexdigest().encode(), str(manifest["plaintext_sha256"]).encode()):
        raise ValueError("The opened file is not the one the message carried.")
    return plaintext


def chunks_of(data: bytes) -> Iterator[bytes]:
    view = memoryview(data)
    for start in range(0, len(data), CHUNK_BYTES):
        yield bytes(view[start : start + CHUNK_BYTES])


def _open_stored(job: ChatReportEvidence, storage: ObjectStorage) -> bytes | ScanVerdict:
    """The file as its sender wrote it, or why there is none."""
    with rls_transaction(SYSTEM_CONTEXT):
        listed = open_transcript(job.report).get("attachments", [])
        source_key = job.attachment.object_key
    manifest = next((item for item in listed if item["attachment_id"] == str(job.attachment_id)), None)
    if manifest is None or not source_key:
        return ScanVerdict.MISSING
    try:
        return decrypt_as_revealed(_read(storage, source_key), manifest)
    except ObjectMissingError:
        return ScanVerdict.MISSING
    except ValueError:
        return ScanVerdict.MISMATCH


def open_unscanned(job: ChatReportEvidence, storage: ObjectStorage) -> bytes | None:
    found = _open_stored(job, storage)
    return found if isinstance(found, bytes) else None


def _examine(job: ChatReportEvidence, storage: ObjectStorage, scanner: MalwareScanner) -> _Opened:
    plaintext = _open_stored(job, storage)
    if isinstance(plaintext, ScanVerdict):
        return _Opened(plaintext)
    is_clean = scanner.scan(io.BytesIO(plaintext)).is_clean
    storage.put(job.output_key, chunks_of(plaintext), OPAQUE)
    return _Opened(ScanVerdict.CLEAN if is_clean else ScanVerdict.INFECTED, len(plaintext))


def process_next(now: datetime, *, storage: ObjectStorage | None = None, scanner: MalwareScanner | None = None) -> bool:
    with rls_transaction(SYSTEM_CONTEXT):
        job = ChatReportEvidence.claim(now)
    if job is None:
        return False
    if job.status == ChatReportEvidence.GIVEN_UP:
        logger.error("A reported file was given up", extra={"event": "chat_evidence_failed", "job_id": str(job.pk)})
        return True
    try:
        opened = _examine(job, storage or object_storage(), scanner or malware_scanner())
    except (ScannerUnavailableError, StorageError, OSError) as outage:
        logger.warning(
            "A reported file waits",
            extra={"event": "chat_evidence_waits", "job_id": str(job.pk), "reason": type(outage).__name__},
        )
        with rls_transaction(SYSTEM_CONTEXT):
            current = job.held()
            if current is not None:
                current.postpone(timezone.now())
        return True
    at = timezone.now()
    with rls_transaction(SYSTEM_CONTEXT):
        current = job.held()
        if current is not None:
            if opened.size is None:
                current.discard_output(at)
            current.verdict = opened.verdict.value
            current.size = opened.size
            current.finished_at = at
            current.end("done")
            current.save()
    return True


def open_evidence(actor: AppUser, report_id: uuid.UUID, evidence_id: uuid.UUID, *, now: datetime) -> ChatReportEvidence:
    """A custodian may open a file the scanner passed. A dangerous one leaves only inside a referral."""
    with reading(actor, now) as caller:
        decision = caller.safeguard()
        report = find_report(caller, report_id)
        evidence = ChatReportEvidence.objects.filter(pk=evidence_id, report=report).first()
        if evidence is None:
            raise NotFoundError("File not found.")
        if evidence.verdict != ScanVerdict.CLEAN or not evidence.output_key:
            raise ConflictError("This file cannot be opened here.")
        caller.record(
            "chat_report.open_file", REPORT, report.pk, decision, is_safeguarding=True, file_id=str(evidence.pk)
        )
        return evidence

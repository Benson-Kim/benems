"""The worker's part: scan the original, rebuild it, and only then make the rebuilt copy available."""

from __future__ import annotations

import logging
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from django.utils import timezone

from apps.documents.domain.kinds import KIND_RULES, FileKind, FileRefusedError, Refusal, identify
from apps.documents.models import UPLOAD_STALE_AFTER, Document, DownloadToken
from apps.documents.rebuild.runner import RebuildFailedError, rebuild
from apps.documents.services.scanning import MalwareScanner, ScannerUnavailableError, malware_scanner
from apps.filestore.models import LEASE
from apps.filestore.storage import (
    ObjectMissingError,
    ObjectStorage,
    ObjectTooLargeError,
    StorageError,
    StoredObject,
    object_storage,
    read_chunks,
)
from apps.platform.services.audit import record_audit_event
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

logger = logging.getLogger(__name__)

_WORK_PREFIX = "benems-file-check-"
# Longer than any check can run, so a folder this old was left behind by a worker that was killed.
_WORK_LIFETIME = LEASE + timedelta(hours=1)
# Longer than any upload can take, and than the time after which another upload may take over.
_UPLOAD_ABANDONED_AFTER = 2 * UPLOAD_STALE_AFTER
_BATCH = 200
_TOKEN_RETENTION = timedelta(days=1)


@dataclass(frozen=True, slots=True)
class _Checked:
    kind: FileKind
    stored: StoredObject


def _check(job: Document, storage: ObjectStorage, scanner: MalwareScanner) -> _Checked:
    with tempfile.TemporaryDirectory(prefix=_WORK_PREFIX) as folder:
        original, rebuilt = Path(folder, "original"), Path(folder, "rebuilt")
        with storage.open(job.quarantine_key) as source, original.open("wb") as target:
            for chunk in read_chunks(source):
                target.write(chunk)
        with original.open("rb") as stream:
            if not scanner.scan(stream).is_clean:
                raise FileRefusedError(Refusal.MALWARE)
            kind = identify(stream)
        rebuild(original, rebuilt, kind)
        with rebuilt.open("rb") as stream:
            stored = storage.put(job.output_key, read_chunks(stream), KIND_RULES[kind].mime)
    return _Checked(kind, stored)


def _finish(job: Document, action: str, outcome: str, change: Callable[[Document, datetime], None]) -> None:
    """Record the result, unless the lease has passed to another worker, whose result then counts."""
    now = timezone.now()
    with rls_transaction(SYSTEM_CONTEXT):
        current = job.held()
        if current is None:
            logger.warning("A lease ended before its work", extra={"event": "file_lease_lost", "job_id": str(job.pk)})
            return
        change(current, now)
        record_audit_event(
            action=action,
            resource_type="document",
            resource_id=str(current.pk),
            outcome=outcome,
            metadata={"status": current.status, "refusal": current.refusal, "attempts": current.attempts},
        )


def _try_again(job: Document, reason: str, *, is_outage: bool) -> None:
    now = timezone.now()
    with rls_transaction(SYSTEM_CONTEXT):
        current = job.held()
        if current is not None and is_outage:
            current.postpone(now)
        elif current is not None:
            current.retry(now)
    logger.error(
        "A file could not be checked",
        extra={"event": "file_job_failed", "job_id": str(job.pk), "reason": reason, "outage": is_outage},
    )


def process_next(now: datetime, *, storage: ObjectStorage | None = None, scanner: MalwareScanner | None = None) -> bool:
    with rls_transaction(SYSTEM_CONTEXT):
        job = Document.claim(now)
    if job is None:
        return False
    if job.status == Document.Status.FAILED:
        logger.error("A file was given up", extra={"event": "file_job_failed", "job_id": str(job.pk)})
        return True
    try:
        checked = _check(job, storage or object_storage(), scanner or malware_scanner())
    except FileRefusedError as refused:
        refusal = refused.refusal
        _finish(job, "document.reject", "denied", lambda current, at: current.reject(refusal, at))
    except ObjectTooLargeError:
        _finish(job, "document.reject", "denied", lambda current, at: current.reject(Refusal.TOO_LARGE, at))
    except (ObjectMissingError, RebuildFailedError) as failure:
        _try_again(job, type(failure).__name__, is_outage=False)
    except (ScannerUnavailableError, StorageError, OSError) as outage:
        _try_again(job, type(outage).__name__, is_outage=True)
    else:
        _finish(
            job, "document.publish", "success", lambda current, at: current.publish(checked.kind, checked.stored, at)
        )
    return True


def remove_old_work(now: datetime) -> None:
    """Delete the copies that a killed worker left on this machine."""
    for folder in Path(tempfile.gettempdir()).glob(f"{_WORK_PREFIX}*"):
        try:
            if folder.stat().st_mtime <= (now - _WORK_LIFETIME).timestamp():
                shutil.rmtree(folder)
        except OSError:
            logger.warning("An old work folder could not be removed", extra={"event": "work_folder_left"})


def remove_expired(now: datetime) -> None:
    with rls_transaction(SYSTEM_CONTEXT):
        DownloadToken.objects.filter(expires_at__lt=now - _TOKEN_RETENTION).delete()
        abandoned = Document.objects.select_for_update(skip_locked=True).filter(
            status=Document.Status.UPLOADING, upload_started_at__lte=now - _UPLOAD_ABANDONED_AFTER
        )
        for document in abandoned.order_by("upload_started_at", "pk")[:_BATCH]:
            document.abandon_upload(now)
    remove_old_work(now)

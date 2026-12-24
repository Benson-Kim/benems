"""The worker's part: write a released export from its frozen rows, and clear what has run out."""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from django.db.models import Q
from django.utils import timezone

from apps.exports.domain.cells import unpack
from apps.exports.models import Export, ExportFormat, ExportRows
from apps.exports.services.rendering import FORMATS, Sheet, subtitle
from apps.filestore.storage import ObjectStorage, StorageError, object_storage
from apps.platform.services.audit import record_audit_event
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

logger = logging.getLogger(__name__)

_EXPIRE_BATCH = 200


def _sheet(export: Export, rows: list[list[object]]) -> Sheet:
    return Sheet(
        title=export.dataset_label,
        subtitle=subtitle(export.purpose, export.created_at.astimezone(UTC), export.row_count),
        header=[column["label"] for column in export.columns],
        rows=[[unpack(value) for value in row] for row in rows],
    )


def process_next(now: datetime, *, storage: ObjectStorage | None = None) -> bool:
    with rls_transaction(SYSTEM_CONTEXT):
        job = Export.claim(now)
        rows = ExportRows.objects.filter(export=job).values_list("rows", flat=True).first() if job else None
    if job is None:
        return False
    if job.status == Export.Status.FAILED or rows is None:
        logger.error("An export was given up", extra={"event": "file_job_failed", "job_id": str(job.pk)})
        return True
    rule = FORMATS[ExportFormat(job.format)]
    try:
        content = rule.write(_sheet(job, rows))
        stored = (storage or object_storage()).put(job.output_key, [content], rule.mime)
    except Exception as failure:
        # Whatever went wrong, the job must not be left to wait for its lease to end.
        logger.exception("An export could not be written", extra={"event": "file_job_failed", "job_id": str(job.pk)})
        with rls_transaction(SYSTEM_CONTEXT):
            current = job.held()
            if current is not None and isinstance(failure, StorageError | OSError):
                current.postpone(timezone.now())
            elif current is not None:
                current.retry(timezone.now())
        return True
    with rls_transaction(SYSTEM_CONTEXT):
        current = job.held()
        if current is None:
            logger.warning("A lease ended before its work", extra={"event": "file_lease_lost", "job_id": str(job.pk)})
            return True
        current.complete(stored, timezone.now())
        record_audit_event(
            action="export.write",
            resource_type="export",
            resource_id=str(current.pk),
            outcome="success",
            metadata={"rows": current.row_count, "size": stored.size},
        )
    return True


def remove_expired(now: datetime) -> None:
    waiting = Q(status__in=[Export.Status.AWAITING_APPROVAL, Export.Status.READY], expires_at__lte=now)
    with rls_transaction(SYSTEM_CONTEXT):
        due = Export.objects.select_for_update(skip_locked=True).filter(waiting).order_by("expires_at", "pk")
        for export in due[:_EXPIRE_BATCH]:
            export.expire(now)

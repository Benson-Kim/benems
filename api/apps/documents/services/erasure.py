"""Deleting the files of records whose person is being erased."""

from __future__ import annotations

import uuid
from collections.abc import Collection
from datetime import datetime

from apps.documents.models import Document
from apps.documents.services.subjects import hold_subject, subject_types


def erase_files(subject_ids: Collection[uuid.UUID], *, now: datetime) -> int:
    """Delete these records' documents and return how many there were. The stored copies go with the worker's
    next round of clearing up.

    The caller runs this in its own system transaction, once it has made sure that no legal hold forbids it.
    A file belongs to the record it was added to, so name every record of the person that can have files.
    """
    for subject_type in subject_types():
        for subject_id in sorted(set(subject_ids)):
            hold_subject(subject_type, subject_id)
    found = Document.objects.select_for_update().filter(subject_id__in=subject_ids)
    documents = list(found.order_by("pk"))
    for document in documents:
        document.discard_files(now)
    Document.objects.filter(pk__in=[document.pk for document in documents]).delete()
    return len(documents)

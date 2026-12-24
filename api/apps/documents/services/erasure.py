"""Deleting the files of records whose person is being erased."""

from __future__ import annotations

import uuid
from collections.abc import Collection
from datetime import datetime

from apps.documents.models import Document
from apps.documents.services.subjects import files_of_person, hold_graduate, hold_subject, subject_types


def erase_files(subject_ids: Collection[uuid.UUID], *, now: datetime) -> int:
    """Delete these records' documents and return how many there were. The stored copies go with the worker's
    next round of clearing up.

    The caller runs this in its own system transaction, once it has made sure that no legal hold forbids it.
    A file belongs to the record or the graduate's scope it was added to, so name every record of the person that
    can have files.
    """
    for subject_type in subject_types():
        for subject_id in sorted(set(subject_ids)):
            hold_subject(subject_type, subject_id)
    for subject_id in sorted(set(subject_ids)):
        hold_graduate(subject_id)
    documents = list(files_of_person(subject_ids).select_for_update().order_by("pk"))
    for document in documents:
        document.discard_files(now)
    Document.objects.filter(pk__in=[document.pk for document in documents]).delete()
    return len(documents)

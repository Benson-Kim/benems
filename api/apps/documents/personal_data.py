from __future__ import annotations

import uuid

from django.db.models import QuerySet
from django.utils import timezone

from apps.documents.models import Document
from apps.documents.services.erasure import erase_files
from apps.documents.services.subjects import files_of_person
from apps.platform.services.personal_data import ANY_KIND, PersonalData, Subject, registry

_DIGEST = "A one-way digest"


def _record_ids(subject: Subject) -> list[uuid.UUID]:
    """A file belongs to a person's own record, to one that is only about them, or to their scope as a graduate."""
    return [subject.subject_id, *subject.records]


def _files_of(subject: Subject) -> QuerySet[Document]:
    return files_of_person(_record_ids(subject)).order_by("pk")


registry.declare(
    PersonalData(
        "documents.Document",
        rows={ANY_KIND: _files_of},
        delete_rows=True,
        erase_with=lambda subject: erase_files(_record_ids(subject), now=timezone.now()),
    ),
    PersonalData("documents.DownloadToken", keep={"token_hash": _DIGEST, "session_key_hash": _DIGEST}),
)

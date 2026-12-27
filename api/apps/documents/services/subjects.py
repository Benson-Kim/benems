"""How this app learns which record a file belongs to, without depending on the apps that own those records.

An owning app registers a resolver for its record type. The resolver answers with the record's scope, or None
when the record does not exist, so a caller can never attach a file to a record under a scope of their choosing.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import datetime

from django.db import connection
from django.db.models import Q, QuerySet

from apps.documents.domain.purposes import Purpose
from apps.documents.models import Document
from apps.identity.domain.roles import ScopeType


@dataclass(frozen=True, slots=True)
class SubjectScope:
    scope_type: ScopeType
    scope_id: uuid.UUID | None


# Scopes that stand for one person, with the kind of person each belongs to.
OWN_SCOPES = {ScopeType.GRADUATE: "beneficiary", ScopeType.DONOR_PARTNER: "donor_partner"}
SubjectResolver = Callable[[uuid.UUID], SubjectScope | None]


@dataclass(frozen=True, slots=True)
class _Subject:
    resolver: SubjectResolver
    purposes: frozenset[Purpose]


_subjects: dict[str, _Subject] = {}


def register_subject(subject_type: str, resolver: SubjectResolver, purposes: Collection[Purpose]) -> None:
    """``purposes`` are the only ones this record's files may have. A purpose decides who may open a file, so
    a record must not accept one that is weaker than the record itself."""
    if not purposes:
        raise ValueError(f"Record type {subject_type!r} needs at least one purpose.")
    _subjects[subject_type] = _Subject(resolver, frozenset(purposes))


def unregister_subject(subject_type: str) -> None:
    _subjects.pop(subject_type, None)


def subject_types() -> list[str]:
    return sorted(_subjects)


def accepts(subject_type: str, purpose: Purpose) -> bool:
    subject = _subjects.get(subject_type)
    return subject is not None and purpose in subject.purposes


def resolve_subject(subject_type: str, subject_id: uuid.UUID) -> SubjectScope | None:
    subject = _subjects.get(subject_type)
    return subject.resolver(subject_id) if subject else None


def _hold(key: str) -> None:
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", [key])


def hold_subject(subject_type: str, subject_id: uuid.UUID) -> None:
    """Until this transaction ends, no file is added to the record while it moves, and the other way round."""
    _hold(f"document-subject:{subject_type}:{subject_id}")


def hold_own_scope(person_id: uuid.UUID) -> None:
    """Until this transaction ends, no file is added to the person's own scope while they are erased, and the other
    way round. Their scope has the id of their record."""
    _hold(f"document-own-scope:{person_id}")


def files_of_person(record_ids: Collection[uuid.UUID]) -> QuerySet[Document]:
    """The files added to these records, or straight to a scope of one person that has the id of one."""
    on_their_scope = Q(scope_type__in=[scope.value for scope in OWN_SCOPES], scope_id__in=record_ids)
    return Document.objects.filter(Q(subject_id__in=record_ids) | on_their_scope)


def move_subject(subject_type: str, subject_id: uuid.UUID, scope: SubjectScope) -> int:
    """Take a record's files along when it moves to another scope. The owning app calls this in the system
    transaction that moves the record; until then its files stay closed to everyone."""
    hold_subject(subject_type, subject_id)
    return Document.objects.filter(subject_type=subject_type, subject_id=subject_id).update(
        scope_type=scope.scope_type.value, scope_id=scope.scope_id
    )


def release_files(files: QuerySet[Document], now: datetime) -> int:
    """Delete these documents and every download token for them, and return how many there were. The stored copies go
    with the worker's next round of clearing up."""
    documents = list(files.select_for_update().order_by("pk"))
    for document in documents:
        document.discard_files(now)
    Document.objects.filter(pk__in=[document.pk for document in documents]).delete()
    return len(documents)


def withdraw_subject_files(subject_type: str, subject_ids: Collection[uuid.UUID], now: datetime) -> int:
    """For a record whose reader has lost the right to its files. Call it in the system transaction that takes the
    right away: a download either held the file first or finds it gone."""
    for subject_id in sorted(set(subject_ids)):
        hold_subject(subject_type, subject_id)
    return release_files(Document.objects.filter(subject_type=subject_type, subject_id__in=subject_ids), now)

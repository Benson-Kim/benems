"""How this app learns which record a file belongs to, without depending on the apps that own those records.

An owning app registers a resolver for its record type. The resolver answers with the record's scope, or None
when the record does not exist, so a caller can never attach a file to a record under a scope of their choosing.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Collection
from dataclasses import dataclass

from django.db import connection
from django.db.models import Q, QuerySet

from apps.documents.domain.purposes import Purpose
from apps.documents.models import Document
from apps.identity.domain.roles import ScopeType


@dataclass(frozen=True, slots=True)
class SubjectScope:
    scope_type: ScopeType
    scope_id: uuid.UUID | None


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


def hold_graduate(beneficiary_id: uuid.UUID) -> None:
    """Until this transaction ends, no file is added to the graduate's scope while they are erased, and the other
    way round. Their scope has the id of their beneficiary record."""
    _hold(f"document-graduate:{beneficiary_id}")


def files_of_person(record_ids: Collection[uuid.UUID]) -> QuerySet[Document]:
    """The files added to these records, or straight to a graduate's scope that has the id of one."""
    on_their_scope = Q(scope_type=ScopeType.GRADUATE.value, scope_id__in=record_ids)
    return Document.objects.filter(Q(subject_id__in=record_ids) | on_their_scope)


def move_subject(subject_type: str, subject_id: uuid.UUID, scope: SubjectScope) -> int:
    """Take a record's files along when it moves to another scope. The owning app calls this in the system
    transaction that moves the record; until then its files stay closed to everyone."""
    hold_subject(subject_type, subject_id)
    return Document.objects.filter(subject_type=subject_type, subject_id=subject_id).update(
        scope_type=scope.scope_type.value, scope_id=scope.scope_id
    )

"""Who may act on a document. A document the actor may not open is reported exactly like one that does not exist."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from apps.documents.domain.purposes import PURPOSE_RULES, Purpose
from apps.documents.models import Document
from apps.documents.services.subjects import SubjectScope, accepts, resolve_subject
from apps.identity.domain.policy import AuthorizationContext, PolicyDecision
from apps.identity.domain.roles import ScopeType
from apps.identity.models import AppUser
from apps.identity.services.authorization import authorize
from apps.identity.services.compartments import in_own_compartment
from apps.identity.services.place_rules import access_has_ended, speaks_for
from apps.identity.services.scopes import resolve_scope
from apps.platform.domain.errors import NotFoundError, PermissionDeniedError, ValidationError
from apps.platform.services.paging import CursorPage, Keyset, cursor_page
from apps.platform.services.rls import actor_context_for_user, rls_transaction

NEWEST_FIRST = Keyset("documents", ("-created_at", "id"))


@dataclass(frozen=True, slots=True)
class Place:
    """Where files of one purpose belong: a record, or a scope when there is no record."""

    purpose: Purpose
    scope_type: ScopeType | None = None
    scope_id: uuid.UUID | None = None
    subject_type: str = ""
    subject_id: uuid.UUID | None = None


def authorize_purpose(
    actor: AppUser,
    purpose: Purpose,
    scope_type: ScopeType,
    scope_id: uuid.UUID | None,
    now: datetime,
    *,
    adding: bool = False,
) -> PolicyDecision:
    rule = PURPOSE_RULES[purpose]
    scope = resolve_scope(scope_type, scope_id, "")
    on_both_sides = adding and speaks_for(actor, scope_id, now)
    decision = authorize(
        actor,
        rule.adding if adding else rule.action,
        AuthorizationContext(
            now=now,
            required_scope=scope.target,
            scope_ancestors=scope.ancestors,
            sensitivity=rule.sensitivity,
            conflicted_member_ids=frozenset({str(actor.pk)}) if on_both_sides else frozenset(),
        ),
    )
    if decision.grant is not None and access_has_ended(decision.grant.role, scope_id):
        raise PermissionDeniedError
    return decision


def _require_same_scope(document: Document) -> None:
    """The record a file belongs to decides who may open it, as that record is today."""
    if document.subject_id is None:
        return
    current = resolve_subject(document.subject_type, document.subject_id)
    if current is None or (current.scope_type, current.scope_id) != (document.scope_type, document.scope_id):
        raise PermissionDeniedError


def authorize_document(actor: AppUser, document: Document, now: datetime, *, adding: bool = False) -> PolicyDecision:
    _require_same_scope(document)
    return authorize_purpose(
        actor, Purpose(document.purpose), ScopeType(document.scope_type), document.scope_id, now, adding=adding
    )


@in_own_compartment
def find_document(
    actor: AppUser, document_id: uuid.UUID, now: datetime, *, adding: bool = False
) -> tuple[Document, PolicyDecision]:
    """``adding``: the person is about to change what the document holds, not to read it."""
    ctx = actor_context_for_user(actor)
    if ctx is None:
        raise NotFoundError("Document not found.")
    with rls_transaction(ctx):
        document = Document.objects.filter(pk=document_id).first()
    if document is None:
        raise NotFoundError("Document not found.")
    try:
        return document, authorize_document(actor, document, now, adding=adding)
    except PermissionDeniedError:
        raise NotFoundError("Document not found.") from None


def _scope_of(place: Place) -> SubjectScope:
    if place.subject_id is not None:
        if place.scope_type is not None or not place.subject_type:
            raise ValidationError("Name the record with its type, or a scope, not both.")
        known = accepts(place.subject_type, place.purpose)
        scope = resolve_subject(place.subject_type, place.subject_id) if known else None
        if scope is None:
            raise NotFoundError("The record was not found.")
        return scope
    if place.scope_type is None or place.subject_type:
        raise ValidationError("Name the record the file belongs to, or a scope.")
    if (place.scope_type is ScopeType.ORGANIZATION) != (place.scope_id is None):
        raise ValidationError("Every scope except the organization needs its id.")
    return SubjectScope(place.scope_type, place.scope_id)


def authorize_place(
    actor: AppUser, place: Place, now: datetime, *, adding: bool = False
) -> tuple[SubjectScope, PolicyDecision]:
    scope = _scope_of(place)
    try:
        return scope, authorize_purpose(actor, place.purpose, scope.scope_type, scope.scope_id, now, adding=adding)
    except PermissionDeniedError:
        if place.subject_id is not None:
            raise NotFoundError("The record was not found.") from None
        raise


@in_own_compartment
def list_documents(
    actor: AppUser, place: Place, *, now: datetime, cursor: str | None, limit: int
) -> CursorPage[Document]:
    """The files of one record or scope, after the policy that governs their purpose has allowed it."""
    scope, _ = authorize_place(actor, place, now)
    ctx = actor_context_for_user(actor)
    if ctx is None:
        return CursorPage([], None)
    with rls_transaction(ctx):
        found = Document.objects.filter(
            purpose=place.purpose.value,
            subject_type=place.subject_type,
            subject_id=place.subject_id,
            scope_type=scope.scope_type.value,
            scope_id=scope.scope_id,
        )
        return cursor_page(found, NEWEST_FIRST, cursor=cursor, limit=limit)

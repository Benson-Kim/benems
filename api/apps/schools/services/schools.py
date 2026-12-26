"""Schools and colleges. Creating one also registers its access scope, in the same transaction."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import TypedDict

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from apps.identity.domain.policy import Action, AuthorizationContext, PolicyDecision
from apps.identity.domain.roles import ScopeType
from apps.identity.models import AppUser, ScopeNode
from apps.identity.services.authorization import acting_role, authorize
from apps.identity.services.compartments import in_own_compartment
from apps.identity.services.scopes import register_record_scope, rename_record_scope
from apps.platform.domain.errors import ConflictError, NotFoundError, ValidationError
from apps.platform.domain.text import fold_label
from apps.platform.records import VersionGuard
from apps.platform.services.audit import record_audit_event
from apps.platform.services.paging import CursorPage, Keyset, cursor_page
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.schools.domain.codes import clean_name, normalize_code
from apps.schools.models import School, SchoolCategory
from apps.schools.services.access import acting_as, reach_for, school_scope

NOT_FOUND = "School not found."
MAX_SEARCH = 100
_ORDER = Keyset("schools", ("name", "id"))


@dataclass(frozen=True, slots=True)
class SchoolDetails:
    code: str
    name: str
    category: SchoolCategory
    county: str = ""
    school_type: str = ""


class SchoolChanges(TypedDict, total=False):
    """Only the fields present change."""

    name: str
    category: str
    county: str
    school_type: str


def _registered_scope(name: str) -> ScopeNode | None:
    with rls_transaction(SYSTEM_CONTEXT):
        return ScopeNode.objects.filter(kind=ScopeType.SCHOOL.value, name_key=fold_label(name)).first()


def _record(action: str, school: School, actor: AppUser, decision: PolicyDecision, **metadata: object) -> None:
    record_audit_event(
        action=action,
        resource_type="school",
        resource_id=str(school.pk),
        outcome="success",
        actor_id=actor.pk,
        actor_role=acting_role(decision),
        policy_id=decision.policy_id,
        metadata={"version": school.version, **metadata},
    )


def _authorize_scope_change(actor: AppUser, now: datetime) -> None:
    """A scope decides who can be given access, so naming one takes more than managing schools."""
    authorize(actor, Action.ACCESS_SCOPE_MANAGE, AuthorizationContext(now=now))


def register_school(actor: AppUser, details: SchoolDetails, now: datetime) -> tuple[School, bool]:
    """Add a school, and register its name as a scope when it is not one yet, which the second value says.
    The caller authorizes and audits, so an import can record one event for many rows."""
    code, name = normalize_code(details.code), clean_name(details.name)
    scope = _registered_scope(name)
    registered = scope is None
    if scope is None:
        _authorize_scope_change(actor, now)
    try:
        # Together, so a caller that handles the refusal is not left with a scope that has no school.
        with transaction.atomic():
            scope = scope or register_record_scope(ScopeType.SCHOOL, name, created_by=actor, actor=actor, now=now)
            school = School.objects.create(
                id=scope.pk,
                scope=scope,
                code=code,
                name=scope.name,
                category=details.category,
                county=details.county.strip(),
                school_type=details.school_type.strip(),
                created_at=now,
                updated_at=now,
            )
    except IntegrityError:
        raise ConflictError("A school with this code or name already exists.") from None
    return school, registered


@in_own_compartment
def create_school(actor: AppUser, details: SchoolDetails, *, now: datetime | None = None) -> School:
    now = now or timezone.now()
    decision = authorize(actor, Action.SCHOOL_MANAGE, AuthorizationContext(now=now))
    with acting_as(actor):
        school, registered = register_school(actor, details, now)
        linked = school.scope.linked_access.as_metadata() if registered else {}
        _record("school.create", school, actor, decision, scope_registered=registered, **linked)
    return school


def hold_active_school(school_id: uuid.UUID) -> School:
    """Keep the school from being archived until the transaction ends. Callers authorize first."""
    with rls_transaction(SYSTEM_CONTEXT):
        school = School.objects.select_for_update(no_key=True).filter(pk=school_id).first()
    if school is None:
        raise NotFoundError(NOT_FOUND)
    if school.archived_at is not None:
        raise ConflictError("This school is archived. Restore it first.")
    return school


def find_school(actor: AppUser, school_id: uuid.UUID, now: datetime) -> School:
    """The school, if ``actor`` may see it. Call inside acting_as(actor)."""
    reach = reach_for(actor, Action.SCHOOL_VIEW, now)
    school = School.objects.filter(reach.filter("pk"), pk=school_id).first()
    if school is None:
        raise NotFoundError(NOT_FOUND)
    return school


def get_school(actor: AppUser, school_id: uuid.UUID, *, now: datetime | None = None) -> School:
    with acting_as(actor):
        return find_school(actor, school_id, now or timezone.now())


def list_schools(
    actor: AppUser,
    *,
    search: str = "",
    archived: bool = False,
    cursor: str | None = None,
    limit: int = 50,
    now: datetime | None = None,
) -> CursorPage[School]:
    term = search.strip()
    if len(term) > MAX_SEARCH:
        raise ValidationError(f"Search for {MAX_SEARCH} characters or fewer.")
    with acting_as(actor):
        rows = School.objects.filter(
            reach_for(actor, Action.SCHOOL_VIEW, now or timezone.now()).filter("pk"), archived_at__isnull=not archived
        )
        if term:
            rows = rows.filter(Q(name__icontains=term) | Q(code__icontains=term))
        return cursor_page(rows, _ORDER, cursor=cursor, limit=limit)


def _lock_school(
    actor: AppUser, school_id: uuid.UUID, expected: VersionGuard, now: datetime
) -> tuple[School, PolicyDecision]:
    find_school(actor, school_id, now)
    decision = authorize(
        actor, Action.SCHOOL_MANAGE, AuthorizationContext(now=now, required_scope=school_scope(school_id))
    )
    school = School.objects.select_for_update(no_key=True).filter(pk=school_id).first()
    if school is None:
        raise NotFoundError(NOT_FOUND)
    expected.check(school.version)
    return school, decision


def revise_school(actor: AppUser, school: School, changes: SchoolChanges, now: datetime) -> tuple[str, ...]:
    """Apply the changes to a school the caller has locked, and name the fields that changed. The caller
    authorizes and audits, so an import can record one event for many rows."""
    changes = {**changes}
    if "name" in changes:
        changes["name"] = clean_name(changes["name"])
    school.require_active()
    changed = school.apply(changes)
    if "name" in changed:
        _authorize_scope_change(actor, now)
        school.scope = rename_record_scope(school.scope_id, school.name, now=now)
    if changed:
        school.save_revision(changed, now)
    return changed


def update_school(
    actor: AppUser, school_id: uuid.UUID, expected: VersionGuard, changes: SchoolChanges, *, now: datetime | None = None
) -> School:
    """Change a school's details. Its code is fixed. A new name also renames its scope, so the access people
    already hold keeps working."""
    now = now or timezone.now()
    with acting_as(actor):
        school, decision = _lock_school(actor, school_id, expected, now)
        changed = revise_school(actor, school, changes, now)
        if changed:
            linked = school.scope.linked_access.as_metadata() if "name" in changed else {}
            _record("school.update", school, actor, decision, fields=list(changed), **linked)
    return school


def archive_school(
    actor: AppUser, school_id: uuid.UUID, expected: VersionGuard, reason: str, *, now: datetime | None = None
) -> School:
    now = now or timezone.now()
    with acting_as(actor):
        school, decision = _lock_school(actor, school_id, expected, now)
        # The actor cannot see their own beneficiary record, which counts all the same.
        with rls_transaction(SYSTEM_CONTEXT):
            in_use = school.beneficiaries.filter(archived_at__isnull=True).exists()
        if in_use:
            raise ConflictError("Move or archive this school's beneficiaries before archiving the school.")
        school.archive(actor, reason, now)
        _record("school.archive", school, actor, decision)
    return school


def restore_school(
    actor: AppUser, school_id: uuid.UUID, expected: VersionGuard, *, now: datetime | None = None
) -> School:
    now = now or timezone.now()
    with acting_as(actor):
        school, decision = _lock_school(actor, school_id, expected, now)
        school.restore(now)
        _record("school.restore", school, actor, decision)
    return school

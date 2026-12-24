"""Who may change an event or retreat, and the locks a change takes.

Locks go scope name, account, event, day, session, then the facilitator (taken by the database), in every
service. So a service that registers or renames a scope does that first, and leaves the person's own account
unlocked: that call locks accounts itself, and a second round of them could deadlock. Rows are locked in an
elevated block after authorization, because someone who edits one session may not lock its event.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from django.db.models import QuerySet

from apps.identity.domain.policy import Action, AuthorizationContext, PolicyDecision, ScopeRef
from apps.identity.domain.roles import ScopeType
from apps.identity.models import AppUser
from apps.identity.services.authorization import authorize
from apps.missions.domain.programme import AssignmentStatus, EventPhase
from apps.missions.models import FacilitatorAssignment, ProgrammeEvent, RetreatDay, RetreatSession
from apps.platform.domain.errors import ConflictError
from apps.platform.services.acting import elevated, event_scope


def authorize_event(
    user: AppUser, action: Action, event_id: uuid.UUID, now: datetime, *, with_children: bool = False
) -> PolicyDecision:
    return authorize(
        user,
        action,
        AuthorizationContext(now=now, required_scope=event_scope(event_id), delegates_descendants=with_children),
    )


def authorize_retreat(user: AppUser, record: RetreatDay | RetreatSession, now: datetime) -> PolicyDecision:
    return authorize(
        user,
        Action.EVENT_EDIT,
        AuthorizationContext(
            now=now,
            required_scope=ScopeRef(ScopeType(record.scope_kind), record.pk),
            scope_ancestors=(event_scope(record.event_id),),
        ),
    )


def lock_event(user: AppUser, event_id: uuid.UUID) -> ProgrammeEvent:
    with elevated(user):
        return ProgrammeEvent.objects.select_for_update(no_key=True).get(pk=event_id)


def lock_day(user: AppUser, day_id: uuid.UUID) -> RetreatDay:
    with elevated(user):
        return RetreatDay.objects.select_for_update(no_key=True).get(pk=day_id)


def lock_session(user: AppUser, session_id: uuid.UUID) -> RetreatSession:
    with elevated(user):
        return RetreatSession.objects.select_for_update(no_key=True).get(pk=session_id)


def assert_running(event: ProgrammeEvent) -> None:
    """Refuse new work on an event that is archived, cancelled or finished."""
    event.require_active()
    if event.phase in {EventPhase.CANCELLED.value, EventPhase.COMPLETED.value}:
        raise ConflictError(f"This event is {event.phase.lower()}.")


def release_assignments(user: AppUser, assignments: QuerySet[FacilitatorAssignment], now: datetime) -> int:
    """Free every facilitator in ``assignments``. The caller holds the event and has authorized the change."""
    released = 0
    with elevated(user):
        for assignment in (
            assignments.select_for_update(no_key=True).filter(status=AssignmentStatus.ACTIVE.value).order_by("pk")
        ):
            assignment.status = AssignmentStatus.RELEASED.value
            assignment.save_revision(["status"], now)
            released += 1
    return released

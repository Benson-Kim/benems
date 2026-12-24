"""Retreat days, their sessions, and the people who facilitate them."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.identity.domain.policy import Action
from apps.identity.domain.roles import ScopeType
from apps.identity.models import AppUser
from apps.identity.services.scopes import register_record_scope, rename_record_scope
from apps.missions.domain.errors import ResourceConflictError
from apps.missions.domain.programme import (
    FACILITATOR_BUFFER,
    MAX_SESSIONS_PER_DAY,
    AssignmentStatus,
    RetreatDayState,
    assert_day_change,
)
from apps.missions.models import FacilitatorAssignment, RetreatDay, RetreatSession
from apps.missions.selectors.events import get_event
from apps.missions.selectors.retreats import get_assignment, get_day, get_session
from apps.missions.services.access import (
    assert_running,
    authorize_event,
    authorize_retreat,
    lock_day,
    lock_event,
    lock_session,
    release_assignments,
)
from apps.platform.domain.errors import ConflictError, ValidationError
from apps.platform.http.etag import IfMatch
from apps.platform.records import apply_changes, violated_constraint
from apps.platform.services.acting import elevated, hold_accounts, record_success
from apps.teams.selectors.members import current_members

OVERLAP_CONSTRAINT = "missions_facilitator_free"
DUPLICATE_CONSTRAINT = "missions_assignment_once_per_session"


@dataclass(frozen=True, slots=True)
class SessionDraft:
    title: str
    objective: str = ""
    starts_at: datetime | None = None
    ends_at: datetime | None = None


def create_day(
    user: AppUser,
    event_id: uuid.UUID,
    *,
    day_number: int,
    local_date: date | None = None,
    venue: str = "",
    now: datetime | None = None,
) -> RetreatDay:
    now = now or timezone.now()
    get_event(user, event_id, now)
    decision = authorize_event(user, Action.EVENT_EDIT, event_id, now, with_children=True)
    if RetreatDay.objects.filter(event_id=event_id, day_number=day_number).exists():
        raise ConflictError("This event already has that retreat day.")
    scope = register_record_scope(
        ScopeType.RETREAT_DAY, f"Day {day_number}", parent_id=event_id, created_by=user, now=now
    )
    assert_running(lock_event(user, event_id))
    day = RetreatDay.objects.create(
        id=scope.pk,
        event_id=event_id,
        day_number=day_number,
        local_date=local_date,
        venue=venue,
        created_at=now,
        updated_at=now,
    )
    record_success(user, decision, "retreat.day.create", "retreat_day", day.pk, {"event_id": str(event_id)})
    return day


def update_day(
    user: AppUser, day_id: uuid.UUID, changes: Mapping[str, Any], if_match: IfMatch, now: datetime | None = None
) -> RetreatDay:
    """Edit a day. Cancelling it frees its facilitators. A closed day changes only by being reopened."""
    now = now or timezone.now()
    found = get_day(user, day_id, now)
    decision = authorize_retreat(user, found, now)
    hold_accounts(user)
    assert_running(lock_event(user, found.event_id))
    day = lock_day(user, day_id)
    if_match.check(day.version)
    before = RetreatDayState(day.state)
    changed = apply_changes(day, changes, ("local_date", "venue", "state"))
    after = RetreatDayState(day.state)
    assert_day_change(before, after)
    if before == after:
        _assert_day_open(day)
    released = 0
    if after == RetreatDayState.CANCELLED and before != after:
        released = release_assignments(user, FacilitatorAssignment.objects.filter(session__day=day), now)
    day.save_revision(changed, now)
    record_success(
        user, decision, "retreat.day.update", "retreat_day", day.pk, {"state": after.value, "released": released}
    )
    return day


def _assert_times(starts_at: datetime | None, ends_at: datetime | None) -> None:
    if (starts_at is None) != (ends_at is None):
        raise ValidationError("Give both the start and the end of the session, or neither.")
    if starts_at is not None and ends_at is not None and ends_at <= starts_at:
        raise ValidationError("A session must end after it starts.")


def _session_scope_name(day_number: int, title: str) -> str:
    return f"Day {day_number}: {title}"


def create_session(
    user: AppUser, day_id: uuid.UUID, draft: SessionDraft, now: datetime | None = None
) -> RetreatSession:
    now = now or timezone.now()
    found = get_day(user, day_id, now)
    decision = authorize_event(user, Action.EVENT_EDIT, found.event_id, now, with_children=True)
    _assert_times(draft.starts_at, draft.ends_at)
    scope = register_record_scope(
        ScopeType.RETREAT_SESSION,
        _session_scope_name(found.day_number, draft.title),
        parent_id=found.event_id,
        created_by=user,
        now=now,
    )
    assert_running(lock_event(user, found.event_id))
    day = lock_day(user, day_id)
    _assert_day_open(day)
    if RetreatSession.objects.filter(day=day).count() >= MAX_SESSIONS_PER_DAY:
        raise ConflictError(f"A day has at most {MAX_SESSIONS_PER_DAY} sessions.")
    session = RetreatSession.objects.create(
        id=scope.pk,
        event_id=day.event_id,
        day=day,
        title=draft.title,
        objective=draft.objective,
        starts_at=draft.starts_at,
        ends_at=draft.ends_at,
        created_at=now,
        updated_at=now,
    )
    record_success(user, decision, "retreat.session.create", "retreat_session", session.pk, {"day_id": str(day.pk)})
    return session


def _assert_day_open(day: RetreatDay) -> None:
    if day.state in {RetreatDayState.CANCELLED.value, RetreatDayState.COMPLETED.value}:
        raise ConflictError(f"This retreat day is {day.state.lower()}.")


def update_session(
    user: AppUser, session_id: uuid.UUID, changes: Mapping[str, Any], if_match: IfMatch, now: datetime | None = None
) -> RetreatSession:
    """Edit a session. Moving it moves the time its facilitators are blocked, and is refused when one of them
    is taken then."""
    now = now or timezone.now()
    found = get_session(user, session_id, now)
    decision = authorize_retreat(user, found, now)
    title = changes.get("title", found.title)
    if title != found.title:
        # Titles are unique on a day, so a refusal would reveal sessions this person may not see.
        authorize_event(user, Action.EVENT_EDIT, found.event_id, now, with_children=True)
        if_match.check(found.version)
        rename_record_scope(found.pk, _session_scope_name(found.day.day_number, title), now=now)
    else:
        hold_accounts(user)
    assert_running(lock_event(user, found.event_id))
    _assert_day_open(lock_day(user, found.day_id))
    session = lock_session(user, session_id)
    if_match.check(session.version)
    times = (session.starts_at, session.ends_at)
    changed = apply_changes(session, changes, ("title", "objective", "starts_at", "ends_at"))
    _assert_times(session.starts_at, session.ends_at)
    if (session.starts_at, session.ends_at) != times:
        _assert_facilitators_can_follow(user, session)
    try:
        with transaction.atomic():
            session.save_revision(changed, now)
    except IntegrityError as error:
        known = _known_conflict(error)
        if known is None:
            raise
        raise known from None
    record_success(user, decision, "retreat.session.update", "retreat_session", session.pk)
    return session


def _assert_facilitators_can_follow(user: AppUser, session: RetreatSession) -> None:
    with elevated(user):
        people = list(
            session.assignments.filter(status=AssignmentStatus.ACTIVE.value).values_list("facilitator_id", flat=True)
        )
    if people and session.starts_at is None:
        raise ConflictError("Release the facilitators before clearing the session's times.")
    for person in people:
        _assert_free(user, person, session)


def _assert_free(user: AppUser, facilitator_id: uuid.UUID, session: RetreatSession) -> None:
    """Refuse a clash early with the same answer the database gives. The database settles any race."""
    if session.starts_at is None or session.ends_at is None:
        raise ConflictError("Set the session's times before assigning a facilitator.")
    with elevated(user):
        taken = (
            FacilitatorAssignment.objects.filter(
                facilitator_id=facilitator_id,
                status=AssignmentStatus.ACTIVE.value,
                session__starts_at__lt=session.ends_at + FACILITATOR_BUFFER,
                session__ends_at__gt=session.starts_at - FACILITATOR_BUFFER,
            )
            .exclude(session=session)
            .exists()
        )
    if taken:
        raise ResourceConflictError()


def _known_conflict(error: IntegrityError) -> ConflictError | None:
    """The answer for a clash the database settled. None means a fault that must not be reported as a clash."""
    broken = violated_constraint(error)
    if broken == OVERLAP_CONSTRAINT:
        return ResourceConflictError()
    if broken == DUPLICATE_CONSTRAINT:
        return ConflictError("That person already facilitates this session.")
    return None


def assign_facilitator(
    user: AppUser, session_id: uuid.UUID, facilitator_id: uuid.UUID, now: datetime | None = None
) -> FacilitatorAssignment:
    now = now or timezone.now()
    found = get_session(user, session_id, now)
    decision = authorize_retreat(user, found, now)
    hold_accounts(user)
    assert_running(lock_event(user, found.event_id))
    _assert_day_open(lock_day(user, found.day_id))
    session = lock_session(user, session_id)
    current_members({facilitator_id}, now)
    _assert_free(user, facilitator_id, session)
    try:
        with transaction.atomic():
            assignment = FacilitatorAssignment.objects.create(
                session=session,
                event_id=session.event_id,
                facilitator_id=facilitator_id,
                assigned_by=user,
                created_at=now,
                updated_at=now,
            )
    except IntegrityError as error:
        known = _known_conflict(error)
        if known is None:
            raise
        raise known from None
    record_success(
        user,
        decision,
        "retreat.facilitator.assign",
        "facilitator_assignment",
        assignment.pk,
        {"session_id": str(session.pk)},
    )
    return assignment


def release_facilitator(
    user: AppUser, assignment_id: uuid.UUID, if_match: IfMatch, now: datetime | None = None
) -> FacilitatorAssignment:
    now = now or timezone.now()
    found = get_assignment(user, assignment_id, now)
    decision = authorize_retreat(user, found.session, now)
    hold_accounts(user)
    lock_event(user, found.event_id)
    assignment = FacilitatorAssignment.objects.select_for_update(no_key=True).get(pk=assignment_id)
    if_match.check(assignment.version)
    if assignment.status != AssignmentStatus.ACTIVE.value:
        raise ConflictError("This facilitator is already released.")
    assignment.status = AssignmentStatus.RELEASED.value
    assignment.save_revision(["status"], now)
    record_success(user, decision, "retreat.facilitator.release", "facilitator_assignment", assignment.pk)
    return assignment

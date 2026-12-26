"""School visits. Pupils are counted, never named."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Any

from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.missions.domain.enums import EventType
from apps.missions.models import ProgrammeEvent, SchoolVisitProfile
from apps.missions.services.context import EVENT, Caller, acting, finish, named
from apps.missions.services.events import NewEvent, about_new, add_event, begin_part, change_event, check_new
from apps.missions.services.plan import changing_plan, check_programme_dates
from apps.platform.domain.errors import NotFoundError
from apps.platform.domain.text import normalize_label
from apps.platform.records import VersionGuard
from apps.schools.models import School

_DETAILS = ("contact_member_id", "confirmation", "confirmation_reference", "planned_count", "actual_count")


@dataclass(frozen=True, slots=True)
class NewVisit:
    """Without a title it takes the name of its school."""

    school_id: uuid.UUID
    title: str = ""
    owner_id: uuid.UUID | None = None
    contact_member_id: uuid.UUID | None = None
    visit_date: date | None = None
    local_time: time | None = None
    venue: str = ""
    planned_count: int | None = None


def active_school(caller: Caller, school_id: uuid.UUID) -> School:
    """A coordinator may choose any school, including one whose own page they may not open."""
    with caller.elevated():
        school = School.objects.filter(pk=school_id, archived_at__isnull=True).first()
    if school is None:
        raise NotFoundError("School not found.")
    return school


def create_visit(
    user: AppUser, mission_id: uuid.UUID, new: NewVisit, expected: VersionGuard, *, now: datetime
) -> ProgrammeEvent:
    with acting(user, now) as caller:
        school = active_school(caller, new.school_id)
        event = NewEvent(
            type=EventType.SCHOOL_VISIT,
            title=normalize_label(new.title) or school.name[:96].strip(),
            owner_id=new.owner_id,
            starts_on=new.visit_date,
            ends_on=new.visit_date,
            local_time=new.local_time,
            venue=new.venue,
        )
        check_new(event)
        part = begin_part(
            caller,
            mission_id,
            event.title,
            named(new.owner_id, new.contact_member_id),
            also=[] if new.planned_count is None else [Action.MISSION_EDIT_PLANNED_COUNT],
            expected=expected,
        )
        with changing_plan(caller, part.root):
            visit = add_event(caller, part.node, event, part.root)
            SchoolVisitProfile.objects.create(
                event=visit,
                school=school,
                contact_member_id=new.contact_member_id,
                planned_count=new.planned_count,
            )
            check_programme_dates(part.root)
        finish(caller, part.decision, "event.create", EVENT, visit.pk, about_new(visit, part.node))
        return visit


def _change_details(caller: Caller, event: ProgrammeEvent, changes: Mapping[str, Any]) -> list[str]:
    visit = event.visit
    changed = [name for name in _DETAILS if name in changes and getattr(visit, name) != changes[name]]
    for name in changed:
        setattr(visit, name, changes[name])
    if changed:
        visit.save(update_fields=changed)
    return changed


def update_visit(
    user: AppUser, visit_id: uuid.UUID, changes: Mapping[str, Any], expected: VersionGuard, *, now: datetime
) -> ProgrammeEvent:
    return change_event(
        user, visit_id, changes, expected, now=now, of_type=EventType.SCHOOL_VISIT, details=_change_details
    )

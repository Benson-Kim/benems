"""Builds a mission trip the way people do: through the services and the API. Every name is invented."""

from __future__ import annotations

import itertools
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from django.test import Client
from django.utils import timezone

from apps.identity.domain.roles import Role, ScopeType, SensitivityTier
from apps.identity.models import AppUser, UserSession
from apps.missions import models as m
from apps.missions.domain.enums import (
    ApprovalCategory,
    ApprovalOutcome,
    EventType,
    LogisticsCategory,
    PhaseCommand,
    PrimaryGroup,
    SchoolConfirmation,
    VolunteerRole,
)
from apps.missions.services import (
    approvals,
    events,
    logistics,
    missions,
    participants,
    retreats,
    visits,
    volunteers,
)
from apps.platform.records import ExpectedVersion
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.schools.models import School
from apps.teams.models import TeamMember
from apps.teams.services import members
from tests import people
from tests.conftest import grant
from tests.teams.support import a_name

_serial = itertools.count(1)
YEAR = timezone.now().year + 1
ARRIVAL = date(YEAR, 6, 1)
DEPARTURE = date(YEAR, 6, 20)
FIRST_RETREAT_DAY = date(YEAR, 6, 10)
REASON = "A reason worth recording"


def now() -> datetime:
    return timezone.now()


def at(day: date, hour: int, minute: int = 0) -> datetime:
    """An hour of the day where the organization works, which is three hours ahead of UTC all year."""
    return datetime.combine(day, time(hour, minute), UTC) - timedelta(hours=3)


def _account(user: AppUser) -> AppUser:
    with rls_transaction(SYSTEM_CONTEXT):
        return AppUser.objects.get(pk=user.pk)


def person(*roles: Role) -> AppUser:
    user = people.new_account()
    for role in roles:
        grant(user, role)
    return _account(user)


def cleared(role: Role = Role.MISSION_COORDINATOR, **extra: Any) -> AppUser:
    """Someone whose grant also covers restricted records."""
    user = people.new_account()
    grant(user, role, sensitivity_tier=SensitivityTier.RESTRICTED.value, **extra)
    return _account(user)


def holding(role: Role, kind: ScopeType, scope_id: uuid.UUID, **extra: Any) -> AppUser:
    user = people.new_account()
    grant(user, role, kind, scope_id=scope_id, scope_ref="A scope", **extra)
    return _account(user)


def fresh[M: (m.ProgrammeEvent, m.RetreatDay, m.RetreatSession, m.VolunteerAssignment, m.EventParticipation)](
    row: M,
) -> M:
    with rls_transaction(SYSTEM_CONTEXT):
        return type(row)._default_manager.get(pk=row.pk)


def seen(row: Any) -> ExpectedVersion:
    """The version of a record as it is now, as someone who has just opened its page knows it."""
    return ExpectedVersion(fresh(row).version)


def open_trip(
    coordinator: AppUser, *, starts_on: date | None = ARRIVAL, ends_on: date | None = DEPARTURE, year: int | None = None
) -> m.ProgrammeEvent:
    number = next(_serial)
    cycle_year = year or (starts_on.year if starts_on else YEAR)
    new = missions.NewMission(
        event=events.NewEvent(EventType.MISSION_TRIP, f"Trip {number}", starts_on=starts_on, ends_on=ends_on),
        occurrence_code=f"MT-{cycle_year}-{number}",
        cycle_label=f"Cycle {cycle_year}",
        cycle_year=cycle_year,
    )
    return missions.create_mission(coordinator, new, now=now())


@dataclass(slots=True)
class Programme:
    """A mission trip with one confirmed school visit and a retreat, run by ``coordinator``."""

    coordinator: AppUser
    focal_point: AppUser
    trip: m.ProgrammeEvent
    school: School
    visit: m.ProgrammeEvent
    retreat: m.ProgrammeEvent
    days: list[m.RetreatDay] = field(default_factory=list)
    sessions: list[m.RetreatSession] = field(default_factory=list)

    def member(self, **fields: Any) -> TeamMember:
        return members.create_member(
            person(Role.LEADERSHIP_COORDINATOR), members.NewMember(name=a_name(), **fields), now=now()
        ).member

    def participant(self, event: m.ProgrammeEvent | None = None, group: PrimaryGroup = PrimaryGroup.US_BOARD) -> Any:
        return participants.add_participant(
            self.coordinator, (event or self.retreat).pk, self.member().pk, group, now=now()
        )

    def session(self, day: m.RetreatDay, title: str, start: time | None = time(9), end: time | None = time(10)) -> Any:
        new = retreats.NewSession(title=title, start_time=start, end_time=end)
        return retreats.create_session(self.coordinator, day.pk, new, now=now())

    def propose(self, member: TeamMember, event: m.ProgrammeEvent | None = None, **fields: Any) -> Any:
        chosen = event or self.retreat
        new = volunteers.NewAssignment(member_id=member.pk, role=VolunteerRole.FACILITATOR, **fields)
        return volunteers.propose_volunteer(self.coordinator, chosen.pk, new, now=now())

    def confirm(self, assignment: m.VolunteerAssignment) -> m.VolunteerAssignment:
        return volunteers.confirm_volunteer(self.coordinator, assignment.pk, seen(assignment), now=now())

    def book(self, member: TeamMember, event: m.ProgrammeEvent | None = None, **fields: Any) -> m.VolunteerAssignment:
        return self.confirm(self.propose(member, event, **fields))

    def item(self, event: m.ProgrammeEvent | None = None, **fields: Any) -> m.LogisticsItem:
        values = {"category": LogisticsCategory.TRANSPORT, "label": "Bus", "required_quantity": 2, **fields}
        return logistics.add_item(self.coordinator, (event or self.trip).pk, logistics.NewItem(**values), now=now())

    def count(self, day: m.RetreatDay | None = None, planned: int | None = 40) -> m.SchoolCohortDayCount:
        new = retreats.NewSchoolCount(self.school.pk, planned_count=planned, roster_reference="RST-27-KB")
        return retreats.add_school_count(self.coordinator, (day or self.days[0]).pk, new, now=now())

    def change_visit(self, changes: Mapping[str, Any]) -> m.ProgrammeEvent:
        return visits.update_visit(self.coordinator, self.visit.pk, changes, seen(self.visit), now=now())

    def decide(self, category: ApprovalCategory, outcome: ApprovalOutcome = ApprovalOutcome.APPROVED) -> m.PlanApproval:
        by = self.focal_point if category == ApprovalCategory.SAFEGUARDING else self.coordinator
        return approvals.decide_plan(by, self.trip.pk, category, outcome, seen(self.trip), now=now())

    def approve_all(self) -> None:
        for category in ApprovalCategory:
            self.decide(category)

    def move(
        self, command: PhaseCommand, event: m.ProgrammeEvent | None = None, *, when: datetime | None = None
    ) -> m.ProgrammeEvent:
        chosen = event or self.trip
        return events.transition_event(self.coordinator, chosen.pk, command, seen(chosen), now=when or now())

    def confirm_trip(self) -> None:
        self.move(PhaseCommand.PLAN)
        self.approve_all()
        self.move(PhaseCommand.CONFIRM)

    def shift(self, days: int) -> m.ProgrammeEvent:
        return missions.reschedule_mission(self.coordinator, self.trip.pk, seen(self.trip), shift_days=days, now=now())

    @property
    def revision(self) -> int:
        return fresh(self.trip).programme_revision


def new_programme(*, first_day: date | None = FIRST_RETREAT_DAY) -> Programme:
    coordinator = person(Role.MISSION_COORDINATOR)
    trip = open_trip(coordinator)
    school = people.new_school()
    visit = visits.create_visit(
        coordinator,
        trip.pk,
        visits.NewVisit(school.pk, visit_date=ARRIVAL + timedelta(days=2), planned_count=60),
        seen(trip),
        now=now(),
    )
    retreat = retreats.create_retreat(coordinator, trip.pk, seen(trip), first_date=first_day, now=now())
    with rls_transaction(SYSTEM_CONTEXT):
        days = list(m.RetreatDay.objects.filter(retreat=retreat).order_by("day_number"))
    programme = Programme(coordinator, person(Role.SAFEGUARDING_FOCAL_POINT), trip, school, visit, retreat, days)
    programme.sessions = [programme.session(day, "Opening") for day in days]
    programme.change_visit({"confirmation": SchoolConfirmation.CONFIRMED})
    return programme


def proved(user: AppUser, *, seconds_ago: float) -> None:
    """The user confirmed who they are with an authenticator that long ago."""
    UserSession.objects.filter(user=user).update(mfa_verified_at=now() - timedelta(seconds=seconds_ago))


def api(path: str) -> str:
    return f"/api/v1/{path}"


def send(client: Client, method: str, path: str, body: object | None = None, **extra: Any) -> Any:
    return people.send(client, api(path), body, method=method, **extra)


def error_of(response: Any) -> dict[str, Any]:
    return dict(response.json()["error"])

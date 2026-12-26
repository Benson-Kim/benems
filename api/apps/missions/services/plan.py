"""The plan of a programme as a whole: its fingerprint, its revision, its readiness and what follows from a change.

Every change to any part of a programme runs inside ``changing_plan``, which compares the plan before and after. A plan
that differs gets the next revision, so approvals of the one before no longer count, and new reminders."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime

from django.db import connection
from django.db.models import Count, Q

from apps.missions.domain import rules
from apps.missions.domain.digest import (
    PlannedActivity,
    PlannedCount,
    PlannedDay,
    PlannedItem,
    PlannedSession,
    Programme,
    programme_digest,
)
from apps.missions.domain.enums import (
    ApprovalCategory,
    ApprovalOutcome,
    EventPhase,
    EventType,
    LogisticsState,
    ReminderKind,
    ReminderStatus,
    RetreatDayState,
    ScheduleField,
    ScheduleSubject,
    SchoolConfirmation,
    SessionState,
)
from apps.missions.models import (
    LogisticsItem,
    PlanApproval,
    ProgrammeEvent,
    ProgrammeReminderIntent,
    RetreatDay,
    RetreatSession,
    ScheduleChange,
    SchoolCohortDayCount,
)
from apps.missions.services.context import Caller, ProgrammeStep, before_locking, before_locking_records
from apps.platform.domain.errors import NotFoundError
from apps.platform.records import VersionGuard
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction


def _programme(event_id: uuid.UUID) -> Programme:
    root = ProgrammeEvent.objects.get(pk=event_id)
    children = ProgrammeEvent.objects.filter(parent_event_id=event_id, archived_at__isnull=True).select_related("visit")
    days = RetreatDay.objects.filter(retreat__parent_event_id=event_id, retreat__archived_at__isnull=True)
    sessions: dict[uuid.UUID, list[PlannedSession]] = {}
    for session in RetreatSession.objects.filter(day__in=days):
        sessions.setdefault(session.day_id, []).append(
            PlannedSession(
                session.pk,
                session.title,
                session.start_time,
                session.end_time,
                session.state == SessionState.CANCELLED,
            )
        )
    counts: dict[uuid.UUID, list[PlannedCount]] = {}
    for count in SchoolCohortDayCount.objects.filter(day__in=days):
        counts.setdefault(count.day_id, []).append(PlannedCount(count.school_id, count.planned_count))
    return Programme(
        starts_on=root.starts_on,
        ends_on=root.ends_on,
        venue=root.venue,
        activities=tuple(
            PlannedActivity(
                event_id=child.pk,
                type=child.type,
                starts_on=child.starts_on,
                ends_on=child.ends_on,
                venue=child.venue,
                is_cancelled=child.phase == EventPhase.CANCELLED,
                school_id=child.visit.school_id if child.type == EventType.SCHOOL_VISIT else None,
                planned_count=child.visit.planned_count if child.type == EventType.SCHOOL_VISIT else None,
            )
            for child in children
        ),
        days=tuple(
            PlannedDay(
                number=day.day_number,
                local_date=day.local_date,
                venue=day.venue,
                is_cancelled=day.state == RetreatDayState.CANCELLED,
                sessions=tuple(sessions.get(day.pk, ())),
                counts=tuple(counts.get(day.pk, ())),
            )
            for day in days
        ),
        logistics=tuple(
            PlannedItem(
                item_id=item.pk,
                category=item.category,
                label=item.label,
                required=item.required_quantity,
                unit=item.unit,
                is_cancelled=item.state == LogisticsState.CANCELLED,
            )
            for item in LogisticsItem.objects.filter(
                Q(event_id=event_id) | Q(event__parent_event_id=event_id, event__archived_at__isnull=True)
            )
        ),
    )


def compute_programme_digest(event_id: uuid.UUID) -> str:
    """Of the whole plan, including parts the caller may not see: the plan is approved as one."""
    with rls_transaction(SYSTEM_CONTEXT):
        return programme_digest(_programme(event_id))


# --- Holding a programme --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class HeldProgramme:
    """The event that changes and the one at the root of its programme. They are the same object for a root."""

    root: ProgrammeEvent
    event: ProgrammeEvent

    def require_open(self) -> None:
        self.root.require_active()
        self.event.require_active()
        rules.check_open(EventPhase(self.root.phase), EventPhase(self.event.phase))

    def require_movable(self) -> None:
        self.root.require_active()
        self.event.require_active()
        rules.check_movable(EventPhase(self.root.phase), EventPhase(self.event.phase))


def hold_programme(caller: Caller, event: ProgrammeEvent, expected: VersionGuard | None = None) -> HeldProgramme:
    """Lock the root and then the event, and refuse a stale version of the event."""
    with caller.elevated():
        root_id = event.parent_event_id or event.pk
        before_locking(ProgrammeStep.ROOT, root_id)
        root = ProgrammeEvent.objects.select_for_update(no_key=True).filter(pk=root_id).first()
        found = root
        if event.parent_event_id is not None:
            before_locking(ProgrammeStep.EVENT, event.pk)
            found = ProgrammeEvent.objects.select_for_update(no_key=True).filter(pk=event.pk).first()
    if root is None or found is None:
        raise NotFoundError("Event not found.")
    if expected is not None:
        expected.check(found.version)
    return HeldProgramme(root, found)


# --- Changing the plan ----------------------------------------------------------------------------


@dataclass(slots=True)
class PlanChange:
    """Collects what moved, for the schedule's history."""

    renewed: bool = False
    started: bool = False
    _lines: list[tuple[ScheduleSubject, uuid.UUID, ScheduleField, str, str]] = field(default_factory=list)

    def note(
        self, kind: ScheduleSubject, subject_id: uuid.UUID, name: ScheduleField, before: object, after: object
    ) -> None:
        if before != after:
            self._lines.append((kind, subject_id, name, _written(before), _written(after)))

    def renew(self) -> None:
        """Ask for a new revision even though the plan reads the same, such as after it was called off."""
        self.renewed = True

    def start(self) -> None:
        """A new programme already has its first revision, but no reminders."""
        self.started = True

    def lines(self, root: ProgrammeEvent, caller: Caller) -> list[ScheduleChange]:
        return [
            ScheduleChange(
                event=root,
                programme_revision=root.programme_revision,
                subject_kind=kind.value,
                subject_id=subject_id,
                field=name.value,
                from_value=before,
                to_value=after,
                changed_by=caller.user,
                changed_at=caller.now,
            )
            for kind, subject_id, name, before, after in self._lines
        ]


def _written(value: object) -> str:
    return "" if value is None else str(value)


@contextmanager
def changing_plan(caller: Caller, root: ProgrammeEvent) -> Iterator[PlanChange]:
    """The caller holds the root. Yields with system rights, and settles the revision, history and reminders."""
    change = PlanChange()
    has_plan = root.type == EventType.MISSION_TRIP
    with caller.elevated():
        if connection.vendor == "postgresql":
            # The three days of a retreat change one after the other and are judged together at the end.
            with connection.cursor() as cursor:
                cursor.execute("SET CONSTRAINTS ALL DEFERRED")
        before = compute_programme_digest(root.pk) if has_plan else ""
        yield change
        if has_plan and (change.renewed or compute_programme_digest(root.pk) != before):
            root.programme_revision += 1
            root.save_revision(("programme_revision",), caller.now)
            renew_reminders(root, caller.now)
        elif has_plan and change.started:
            renew_reminders(root, caller.now)
        ScheduleChange.objects.bulk_create(change.lines(root, caller))


def check_programme_dates(root: ProgrammeEvent) -> None:
    """Needs system rights. Parts that are over or called off keep the dates they had."""
    rules.check_dates(root.starts_on, root.ends_on)
    if root.type != EventType.MISSION_TRIP:
        return
    rules.check_cycle(root.trip.cycle_year, root.trip.occurrence_code, root.starts_on)
    closed = [phase.value for phase in rules.CLOSED_PHASES]
    parts = ProgrammeEvent.objects.filter(parent_event=root, archived_at__isnull=True).exclude(phase__in=closed)
    days = [day for pair in parts.values_list("starts_on", "ends_on") for day in pair]
    rules.check_within_trip(days, root.starts_on, root.ends_on)


def _reminder_times(root: ProgrammeEvent) -> dict[tuple[str, uuid.UUID], datetime]:
    """When to remind of what, by kind and subject. Nothing, once the programme is closed or archived."""
    if root.phase in rules.CLOSED_PHASES or root.archived_at is not None:
        return {}
    dated = [(ReminderKind.ARRIVAL, root.pk, root.starts_on)]
    children = ProgrammeEvent.objects.filter(parent_event=root, archived_at__isnull=True)
    for child in children.exclude(phase__in=[phase.value for phase in rules.CLOSED_PHASES]).order_by("pk"):
        kind = ReminderKind.RETREAT if child.type == EventType.RETREAT else ReminderKind.SCHOOL_VISIT
        dated.append((kind, child.pk, child.starts_on))
    return {
        (kind.value, subject_id): rules.reminder_time(kind, day) for kind, subject_id, day in dated if day is not None
    }


def renew_reminders(root: ProgrammeEvent, now: datetime) -> None:
    """Reminders of a date that no longer holds never go out. While the date holds, one that is due but still waits
    for the next run is carried over, and one already handed over stays, so nobody is reminded twice or not at all."""
    times = _reminder_times(root)
    is_waiting: set[tuple[str, uuid.UUID]] = set()
    earlier = ProgrammeReminderIntent.objects.filter(
        event=root,
        programme_revision__lt=root.programme_revision,
        status__in=[ReminderStatus.PENDING.value, ReminderStatus.QUEUED.value],
    )
    before_locking_records("reminders")
    for reminder in earlier.select_for_update().order_by("pk"):
        about = (reminder.kind, reminder.subject_id)
        if times.get(about) == reminder.due_at:
            if reminder.status == ReminderStatus.QUEUED:
                del times[about]
                continue
            is_waiting.add(about)
        reminder.status = ReminderStatus.SUPPRESSED.value
        reminder.settled_at = now
        reminder.save(update_fields=["status", "settled_at"])
    ProgrammeReminderIntent.objects.bulk_create(
        ProgrammeReminderIntent(
            event=root,
            kind=about[0],
            subject_id=about[1],
            programme_revision=root.programme_revision,
            due_at=due_at,
            created_at=now,
        )
        for about, due_at in times.items()
        if due_at > now or about in is_waiting
    )


# --- Readiness ------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class CategoryStatus:
    """``current`` is about the plan as it stands; ``previous`` is the latest one about an earlier plan."""

    category: ApprovalCategory
    current: PlanApproval | None
    previous: PlanApproval | None


def _latest(root: ProgrammeEvent, which: Q) -> dict[str, PlanApproval]:
    decisions = PlanApproval.objects.filter(which, event=root).order_by("category", "-decided_at", "-id")
    return {
        category.value: found
        for category in ApprovalCategory
        if (found := decisions.filter(category=category.value).first()) is not None
    }


def approval_status(root: ProgrammeEvent) -> list[CategoryStatus]:
    """Needs system rights. A decision counts only while both the revision and the plan itself are the same."""
    digest = compute_programme_digest(root.pk)
    is_current = Q(programme_revision=root.programme_revision, programme_digest=digest)
    current, previous = _latest(root, is_current), _latest(root, ~is_current)
    return [
        CategoryStatus(category, current.get(category.value), previous.get(category.value))
        for category in ApprovalCategory
    ]


def day_plans(days: Iterable[RetreatDay]) -> tuple[rules.DayPlan, ...]:
    """Needs system rights."""
    found = list(days)
    planned = dict(
        RetreatSession.objects.filter(day__in=found, state=SessionState.PLANNED.value)
        .values_list("day_id")
        .annotate(total=Count("pk"))
    )
    return tuple(
        rules.DayPlan(day.day_number, day.local_date, day.state == RetreatDayState.CANCELLED, planned.get(day.pk, 0))
        for day in found
    )


def trip_plan(root: ProgrammeEvent, statuses: Iterable[CategoryStatus]) -> rules.TripPlan:
    """Needs system rights."""
    children = list(ProgrammeEvent.objects.filter(parent_event=root, archived_at__isnull=True).select_related("visit"))
    retreat = next(
        (one for one in children if one.type == EventType.RETREAT and one.phase != EventPhase.CANCELLED), None
    )
    return rules.TripPlan(
        phase=EventPhase(root.phase),
        starts_on=root.starts_on,
        ends_on=root.ends_on,
        has_retreat=retreat is not None,
        days=day_plans(RetreatDay.objects.filter(retreat=retreat)) if retreat else (),
        visits=tuple(visit_plan(child) for child in children if child.type == EventType.SCHOOL_VISIT),
        approvals={
            status.category: ApprovalOutcome(status.current.outcome)
            for status in statuses
            if status.current is not None
        },
    )


def visit_plan(event: ProgrammeEvent) -> rules.VisitPlan:
    return rules.VisitPlan(
        starts_on=event.starts_on,
        is_cancelled=event.phase == EventPhase.CANCELLED,
        is_confirmed=event.visit.confirmation == SchoolConfirmation.CONFIRMED,
    )

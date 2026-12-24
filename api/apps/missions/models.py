"""Events, mission trips and retreats. An event, retreat day or session shares its id with the scope that grants
point at, so holding a grant on the scope is holding it on the record."""

from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models
from django.db.models import F, Q

from apps.identity.domain.roles import ScopeType
from apps.missions.domain.programme import (
    MAX_RETREAT_DAYS,
    AssignmentStatus,
    EventPhase,
    EventType,
    RetreatDayState,
)
from apps.platform.records import ArchivableRecord, Versioned, VersionedRecord
from apps.teams.models import TeamMember


class ProgrammeEvent(ArchivableRecord):
    id = models.UUIDField(primary_key=True, editable=False)
    # Constant: a composite key on (id, scope_kind) ties the row to a registered event.
    scope_kind = models.CharField(max_length=32, default=ScopeType.EVENT.value, editable=False)
    type = models.CharField(max_length=32, choices=[(t.value, t.value) for t in EventType])
    title = models.CharField(max_length=128)
    edition = models.CharField(max_length=64, blank=True)
    owner = models.ForeignKey(TeamMember, on_delete=models.PROTECT, null=True, blank=True, related_name="events_owned")
    phase = models.CharField(
        max_length=16, choices=[(p.value, p.value) for p in EventPhase], default=EventPhase.DRAFT.value
    )
    local_date = models.DateField(null=True, blank=True)
    local_time = models.TimeField(null=True, blank=True)
    timezone = models.CharField(max_length=64, blank=True)
    venue = models.CharField(max_length=200, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(scope_kind=ScopeType.EVENT.value), name="missions_event_scope_kind"),
            models.CheckConstraint(
                condition=Q(type__in=sorted(t.value for t in EventType), phase__in=sorted(p.value for p in EventPhase)),
                name="missions_event_known_values",
            ),
            models.CheckConstraint(condition=~Q(title=""), name="missions_event_title_present"),
            models.CheckConstraint(
                condition=Q(local_time__isnull=True) | ~Q(timezone=""), name="missions_event_time_has_zone"
            ),
            models.UniqueConstraint(fields=["id", "type"], name="missions_event_id_type"),
        ]
        indexes = [models.Index(fields=["created_at", "id"], name="missions_event_created_idx")]

    def __str__(self) -> str:
        return self.title


class MissionTrip(Versioned):
    event = models.OneToOneField(ProgrammeEvent, on_delete=models.PROTECT, primary_key=True, related_name="mission")
    # Constant: a composite key on (event_id, event_type) refuses a trip on any other type of event.
    event_type = models.CharField(max_length=32, default=EventType.MISSION_TRIP.value, editable=False)
    occurrence_code = models.CharField(max_length=32, unique=True)
    cycle_label = models.CharField(max_length=64, blank=True)
    planned_arrival = models.DateField(null=True, blank=True)
    planned_departure = models.DateField(null=True, blank=True)
    us_liaison = models.ForeignKey(TeamMember, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    kenya_coordinator = models.ForeignKey(TeamMember, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    # Rises when the dates change, so an approval of the programme can name what it approved.
    programme_revision = models.PositiveIntegerField(default=1)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(event_type=EventType.MISSION_TRIP.value), name="missions_trip_event_type"
            ),
            models.CheckConstraint(
                condition=Q(planned_arrival__isnull=True)
                | Q(planned_departure__isnull=True)
                | Q(planned_departure__gte=F("planned_arrival")),
                name="missions_trip_dates_in_order",
            ),
        ]

    def __str__(self) -> str:
        return self.occurrence_code


class RetreatDay(VersionedRecord):
    id = models.UUIDField(primary_key=True, editable=False)
    scope_kind = models.CharField(max_length=32, default=ScopeType.RETREAT_DAY.value, editable=False)
    event = models.ForeignKey(ProgrammeEvent, on_delete=models.PROTECT, related_name="retreat_days")
    day_number = models.PositiveSmallIntegerField()
    local_date = models.DateField(null=True, blank=True)
    venue = models.CharField(max_length=200, blank=True)
    state = models.CharField(
        max_length=16, choices=[(s.value, s.value) for s in RetreatDayState], default=RetreatDayState.PLANNED.value
    )

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(scope_kind=ScopeType.RETREAT_DAY.value), name="missions_day_scope_kind"),
            models.CheckConstraint(
                condition=Q(day_number__gte=1, day_number__lte=MAX_RETREAT_DAYS), name="missions_day_number_in_range"
            ),
            models.CheckConstraint(
                condition=Q(state__in=sorted(s.value for s in RetreatDayState)), name="missions_day_known_state"
            ),
            models.UniqueConstraint(fields=["event", "day_number"], name="missions_day_unique_number"),
            models.UniqueConstraint(fields=["id", "event"], name="missions_day_id_event"),
        ]

    def __str__(self) -> str:
        return f"Day {self.day_number}"


class RetreatSession(VersionedRecord):
    id = models.UUIDField(primary_key=True, editable=False)
    scope_kind = models.CharField(max_length=32, default=ScopeType.RETREAT_SESSION.value, editable=False)
    event = models.ForeignKey(ProgrammeEvent, on_delete=models.PROTECT, related_name="retreat_sessions")
    day = models.ForeignKey(RetreatDay, on_delete=models.PROTECT, related_name="sessions")
    title = models.CharField(max_length=100)
    objective = models.CharField(max_length=500, blank=True)
    starts_at = models.DateTimeField(null=True, blank=True)
    ends_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(scope_kind=ScopeType.RETREAT_SESSION.value), name="missions_session_scope_kind"
            ),
            models.CheckConstraint(
                condition=Q(starts_at__isnull=True, ends_at__isnull=True)
                | Q(starts_at__isnull=False, ends_at__isnull=False, ends_at__gt=F("starts_at")),
                name="missions_session_times_in_order",
            ),
            models.UniqueConstraint(fields=["id", "event"], name="missions_session_id_event"),
        ]
        indexes = [models.Index(fields=["day", "starts_at", "id"], name="missions_session_day_idx")]

    def __str__(self) -> str:
        return self.title


class FacilitatorAssignment(VersionedRecord):
    """One person facilitating one session. The database keeps the time they are blocked in a column of its own,
    computed from the session, and refuses two active assignments that overlap."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    session = models.ForeignKey(RetreatSession, on_delete=models.PROTECT, related_name="assignments")
    event = models.ForeignKey(ProgrammeEvent, on_delete=models.PROTECT, related_name="facilitator_assignments")
    facilitator = models.ForeignKey(TeamMember, on_delete=models.PROTECT, related_name="facilitations")
    status = models.CharField(
        max_length=16, choices=[(s.value, s.value) for s in AssignmentStatus], default=AssignmentStatus.ACTIVE.value
    )
    assigned_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=sorted(s.value for s in AssignmentStatus)),
                name="missions_assignment_known_status",
            ),
            models.UniqueConstraint(
                fields=["session", "facilitator"],
                condition=Q(status=AssignmentStatus.ACTIVE.value),
                name="missions_assignment_once_per_session",
            ),
        ]
        indexes = [models.Index(fields=["session", "status"], name="missions_assignment_session")]

    def __str__(self) -> str:
        return f"{self.facilitator_id} on {self.session_id} ({self.status})"

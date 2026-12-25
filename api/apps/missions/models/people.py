from __future__ import annotations

from django.db import models
from django.db.models import F, Q

from apps.missions.domain.enums import AssignmentStatus, Attendance, PrimaryGroup, Rsvp, VolunteerRole
from apps.missions.domain.rules import DEFAULT_BUFFER_MINUTES, MAX_BUFFER_MINUTES
from apps.missions.models._checks import choice, one_of
from apps.missions.models.events import ProgrammeEvent
from apps.platform.records import VersionedRecord
from apps.teams.models import TeamMember


class EventParticipation(VersionedRecord):
    """An adult who takes part in an event. Pupils are only ever counted."""

    event = models.ForeignKey(ProgrammeEvent, on_delete=models.PROTECT, editable=False, related_name="participations")
    member = models.ForeignKey(TeamMember, on_delete=models.PROTECT, editable=False, related_name="+")
    group = choice(PrimaryGroup)
    rsvp = choice(Rsvp, Rsvp.NOT_CONTACTED)
    # For a retreat, the sum of its days.
    attendance = choice(Attendance, Attendance.NOT_RECORDED)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["event", "member"], name="missions_participation_once"),
            models.CheckConstraint(condition=one_of("group", PrimaryGroup), name="missions_participation_known_group"),
            models.CheckConstraint(condition=one_of("rsvp", Rsvp), name="missions_participation_known_rsvp"),
            models.CheckConstraint(
                condition=one_of("attendance", Attendance), name="missions_participation_known_attendance"
            ),
        ]

    def __str__(self) -> str:
        return str(self.pk)


class VolunteerAssignment(VersionedRecord):
    """A volunteer's time on an event, a retreat day or a session. A confirmed exclusive one, with the minutes kept
    free around it, never overlaps another of the same person; the database refuses the overlap."""

    event = models.ForeignKey(ProgrammeEvent, on_delete=models.PROTECT, editable=False, related_name="assignments")
    day = models.ForeignKey(
        "missions.RetreatDay", on_delete=models.PROTECT, null=True, editable=False, related_name="assignments"
    )
    session = models.ForeignKey(
        "missions.RetreatSession", on_delete=models.PROTECT, null=True, editable=False, related_name="assignments"
    )
    member = models.ForeignKey(TeamMember, on_delete=models.PROTECT, editable=False, related_name="+")
    role = choice(VolunteerRole)
    exclusive = models.BooleanField(default=True)
    status = choice(AssignmentStatus, AssignmentStatus.PROPOSED)
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    buffer_before = models.PositiveSmallIntegerField(default=DEFAULT_BUFFER_MINUTES)
    buffer_after = models.PositiveSmallIntegerField(default=DEFAULT_BUFFER_MINUTES)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=one_of("role", VolunteerRole), name="missions_assignment_known_role"),
            models.CheckConstraint(
                condition=one_of("status", AssignmentStatus), name="missions_assignment_known_status"
            ),
            models.CheckConstraint(condition=Q(ends_at__gt=F("starts_at")), name="missions_assignment_in_order"),
            models.CheckConstraint(
                condition=Q(buffer_before__lte=MAX_BUFFER_MINUTES, buffer_after__lte=MAX_BUFFER_MINUTES),
                name="missions_assignment_plausible_buffers",
            ),
            models.CheckConstraint(
                condition=Q(session__isnull=True) | Q(day__isnull=False), name="missions_assignment_session_has_day"
            ),
        ]
        indexes = [models.Index(fields=["member", "status"], name="missions_assignment_member_idx")]

    def __str__(self) -> str:
        return str(self.pk)

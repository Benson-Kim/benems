from __future__ import annotations

from django.db import models
from django.db.models import F, Q

from apps.identity.domain.roles import ScopeType
from apps.missions.domain.enums import Attendance, RetreatDayState, SessionState
from apps.missions.domain.rules import MAX_OBJECTIVE, MAX_TITLE, MAX_VENUE, RETREAT_DAYS
from apps.missions.models._checks import at_most, choice, count, one_of, trimmed
from apps.missions.models.events import ProgrammeEvent
from apps.missions.models.people import EventParticipation
from apps.platform.records import VersionedRecord
from apps.schools.models import School
from apps.teams.models import TeamMember


class RetreatDay(VersionedRecord):
    """One of the three days of a retreat. Its key is also the key of its registered scope."""

    id = models.UUIDField(primary_key=True, editable=False)
    scope_kind = models.CharField(max_length=32, default=ScopeType.RETREAT_DAY.value, editable=False)
    retreat = models.ForeignKey(ProgrammeEvent, on_delete=models.PROTECT, editable=False, related_name="days")
    day_number = models.PositiveSmallIntegerField(editable=False)
    local_date = models.DateField(null=True, blank=True)
    venue = models.CharField(max_length=MAX_VENUE, blank=True, default="")
    state = choice(RetreatDayState, RetreatDayState.PLANNED)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(scope_kind=ScopeType.RETREAT_DAY.value), name="missions_day_scope_kind"),
            models.CheckConstraint(
                condition=Q(day_number__gte=1, day_number__lte=RETREAT_DAYS), name="missions_day_number_in_range"
            ),
            models.CheckConstraint(condition=one_of("state", RetreatDayState), name="missions_day_known_state"),
            models.UniqueConstraint(fields=["retreat", "day_number"], name="missions_day_unique_number"),
        ]

    def __str__(self) -> str:
        return f"Day {self.day_number}"


class RetreatSession(VersionedRecord):
    """Part of a retreat day, in local time, so it moves with its day. Its key is also the key of its scope."""

    id = models.UUIDField(primary_key=True, editable=False)
    scope_kind = models.CharField(max_length=32, default=ScopeType.RETREAT_SESSION.value, editable=False)
    day = models.ForeignKey(RetreatDay, on_delete=models.PROTECT, editable=False, related_name="sessions")
    title = models.CharField(max_length=MAX_TITLE)
    objective = models.CharField(max_length=MAX_OBJECTIVE, blank=True, default="")
    start_time = models.TimeField(null=True, blank=True)
    end_time = models.TimeField(null=True, blank=True)
    owner = models.ForeignKey(TeamMember, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    state = choice(SessionState, SessionState.PLANNED)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(scope_kind=ScopeType.RETREAT_SESSION.value), name="missions_session_scope_kind"
            ),
            models.CheckConstraint(condition=trimmed("title"), name="missions_session_title_present_and_trimmed"),
            models.CheckConstraint(condition=one_of("state", SessionState), name="missions_session_known_state"),
            models.CheckConstraint(
                condition=Q(start_time__isnull=True, end_time__isnull=True)
                | Q(start_time__isnull=False, end_time__isnull=False, end_time__gt=F("start_time")),
                name="missions_session_times_in_order",
            ),
        ]

    def __str__(self) -> str:
        return self.title


class RetreatDayAttendance(VersionedRecord):
    day = models.ForeignKey(RetreatDay, on_delete=models.PROTECT, editable=False, related_name="attendance")
    participation = models.ForeignKey(
        EventParticipation, on_delete=models.PROTECT, editable=False, related_name="day_attendance"
    )
    attendance = choice(Attendance, Attendance.NOT_RECORDED)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["day", "participation"], name="missions_day_attendance_once"),
            models.CheckConstraint(condition=one_of("attendance", Attendance), name="missions_day_attendance_known"),
        ]

    def __str__(self) -> str:
        return str(self.pk)


class SchoolCohortDayCount(VersionedRecord):
    """How many pupils of one school are expected and came. Who they are stays on the school's own list, which
    ``roster_reference`` points at."""

    day = models.ForeignKey(RetreatDay, on_delete=models.PROTECT, editable=False, related_name="school_counts")
    school = models.ForeignKey(School, on_delete=models.PROTECT, editable=False, related_name="+")
    planned_count = count()
    actual_count = count()
    custodian = models.ForeignKey(TeamMember, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    roster_reference = models.CharField(max_length=16, blank=True, default="")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["day", "school"], name="missions_cohort_once_a_day"),
            models.CheckConstraint(
                condition=at_most("planned_count") & at_most("actual_count"), name="missions_cohort_plausible_counts"
            ),
            models.CheckConstraint(
                condition=Q(roster_reference="")
                | Q(roster_reference__regex=r"^RST-[0-9]{2}([0-9]{2})?-[A-Z0-9]{1,6}$"),
                name="missions_cohort_roster_reference_format",
            ),
        ]

    def __str__(self) -> str:
        return str(self.pk)

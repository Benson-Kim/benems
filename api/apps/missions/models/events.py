from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import F, Q

from apps.identity.domain.roles import ScopeType
from apps.missions.domain.enums import EventPhase, EventType, SchoolConfirmation
from apps.missions.domain.rules import CHILD_TYPES, MAX_OUTCOME, MAX_TITLE, MAX_VENUE
from apps.missions.models._checks import at_most, choice, count, in_order, one_of, trimmed
from apps.platform.records import ArchivableRecord, archive_state_is_consistent
from apps.schools.models import School
from apps.teams.models import TeamMember


class ProgrammeEvent(ArchivableRecord):
    """An event, or one part of a mission trip. Its key is also the key of its registered scope, so a grant's
    scope_id can be compared with any event_id column directly."""

    id = models.UUIDField(primary_key=True, editable=False)
    scope_kind = models.CharField(max_length=32, default=ScopeType.EVENT.value, editable=False)
    parent_event = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, editable=False, related_name="children"
    )
    type = choice(EventType)
    title = models.CharField(max_length=MAX_TITLE)
    edition = models.CharField(max_length=64, blank=True, default="")
    owner = models.ForeignKey(TeamMember, on_delete=models.PROTECT, null=True, blank=True)
    phase = choice(EventPhase, EventPhase.DRAFT)
    starts_on = models.DateField(null=True, blank=True)
    ends_on = models.DateField(null=True, blank=True)
    local_time = models.TimeField(null=True, blank=True)
    time_zone = models.CharField(max_length=64, default="Africa/Nairobi")
    venue = models.CharField(max_length=MAX_VENUE, blank=True, default="")
    actual_date = models.DateField(null=True, blank=True)
    outcome = models.CharField(max_length=MAX_OUTCOME, blank=True, default="")
    # Counts the plans people have approved or may approve. Only a mission trip's own row uses it.
    programme_revision = models.PositiveIntegerField(default=1)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+")

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(scope_kind=ScopeType.EVENT.value), name="missions_event_scope_kind"),
            models.CheckConstraint(condition=one_of("type", EventType), name="missions_event_known_type"),
            models.CheckConstraint(condition=one_of("phase", EventPhase), name="missions_event_known_phase"),
            models.CheckConstraint(
                condition=(~one_of("type", CHILD_TYPES) | Q(parent_event__isnull=False))
                & (~Q(type=EventType.MISSION_TRIP.value) | Q(parent_event__isnull=True)),
                name="missions_event_type_fits_place",
            ),
            models.CheckConstraint(condition=~Q(parent_event=F("id")), name="missions_event_not_own_parent"),
            models.CheckConstraint(condition=trimmed("title"), name="missions_event_title_present_and_trimmed"),
            models.CheckConstraint(condition=in_order("starts_on", "ends_on"), name="missions_event_dates_in_order"),
            models.CheckConstraint(
                condition=Q(version__gte=1, programme_revision__gte=1), name="missions_event_versions_positive"
            ),
            archive_state_is_consistent("missions_event_archive_consistent"),
            models.UniqueConstraint(
                fields=["parent_event"],
                condition=Q(type=EventType.RETREAT.value),
                name="missions_event_one_retreat",
            ),
        ]
        indexes = [
            models.Index(fields=["-created_at", "-id"], name="missions_event_newest_idx"),
            models.Index(fields=["parent_event", "type"], name="missions_event_parent_idx"),
        ]

    def __str__(self) -> str:
        return self.title


class MissionTripProfile(models.Model):
    """What only a mission trip has. Its version is that of its event."""

    event = models.OneToOneField(ProgrammeEvent, on_delete=models.PROTECT, primary_key=True, related_name="trip")
    occurrence_code = models.CharField(max_length=24, unique=True)
    cycle_label = models.CharField(max_length=64)
    # There is one mission trip a year.
    cycle_year = models.PositiveSmallIntegerField(unique=True)
    us_liaison = models.ForeignKey(
        TeamMember, on_delete=models.PROTECT, null=True, blank=True, related_name="trips_as_liaison"
    )
    kenya_coordinator = models.ForeignKey(
        TeamMember, on_delete=models.PROTECT, null=True, blank=True, related_name="trips_as_coordinator"
    )

    class Meta:
        constraints = [
            models.CheckConstraint(condition=trimmed("cycle_label"), name="missions_trip_cycle_present_and_trimmed"),
            models.CheckConstraint(
                condition=Q(cycle_year__gte=2000, cycle_year__lte=2100), name="missions_trip_plausible_year"
            ),
        ]

    def __str__(self) -> str:
        return self.occurrence_code


class SchoolVisitProfile(models.Model):
    """What only a school visit has. Its version is that of its event. Pupils are counted, never named."""

    event = models.OneToOneField(ProgrammeEvent, on_delete=models.PROTECT, primary_key=True, related_name="visit")
    school = models.ForeignKey(School, on_delete=models.PROTECT, related_name="+")
    contact_member = models.ForeignKey(TeamMember, on_delete=models.PROTECT, null=True, blank=True)
    confirmation = choice(SchoolConfirmation, SchoolConfirmation.PENDING)
    confirmation_reference = models.CharField(max_length=64, blank=True, default="")
    planned_count = count()
    actual_count = count()

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=one_of("confirmation", SchoolConfirmation), name="missions_visit_known_confirmation"
            ),
            models.CheckConstraint(
                condition=at_most("planned_count") & at_most("actual_count"), name="missions_visit_plausible_counts"
            ),
        ]

    def __str__(self) -> str:
        return str(self.pk)

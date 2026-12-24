from __future__ import annotations

import uuid
from datetime import datetime

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.identity.models import AppUser
from apps.scholarships.domain.enums import ApplicationSource, ApplicationState, ChecklistStatus, RevisionKind
from apps.scholarships.domain.rules import (
    DECIDED,
    MAX_REVISIONS_PER_APPLICATION,
    SETTLED_ITEMS,
    ApplicationFacts,
    ChecklistFacts,
    Position,
    shown_to_graduate,
)
from apps.scholarships.models._checks import choices, filled, one_of
from apps.scholarships.models.cycles import ScholarshipCycle


class ScholarshipApplication(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    reference_code = models.CharField(max_length=32, unique=True)
    cycle = models.ForeignKey(ScholarshipCycle, on_delete=models.PROTECT, related_name="applications")
    # Graduates and enrollments belong to other modules, which the graduate directory answers for.
    graduate_id = models.UUIDField()
    enrollment_id = models.UUIDField(null=True, blank=True)
    course_label = models.CharField(max_length=160)
    state = models.CharField(max_length=24, choices=choices(ApplicationState), default=ApplicationState.DRAFT.value)
    current_revision = models.PositiveIntegerField(default=1)
    current_material_revision = models.PositiveIntegerField(default=1)
    received_on = models.DateField(null=True, blank=True)
    source = models.CharField(max_length=24, choices=choices(ApplicationSource))
    provenance_ref = models.CharField(max_length=128, blank=True)
    predecessor_application = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="successors"
    )
    effective_decision = models.OneToOneField(
        "scholarships.ScholarshipDecision", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    withdrawal_reason = models.CharField(max_length=500, blank=True)
    archived_at = models.DateTimeField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1)
    # Counts only the changes a graduate can see, so their page never hints at a review being filed.
    portal_version = models.PositiveIntegerField(default=1)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["cycle", "graduate_id"],
                condition=Q(archived_at__isnull=True),
                name="scholarships_application_one_per_cycle",
            ),
            models.UniqueConstraint(fields=["graduate_id", "id"], name="scholarships_application_graduate_key"),
            models.CheckConstraint(
                condition=Q(current_material_revision__gte=1) & Q(current_material_revision__lte=F("current_revision")),
                name="scholarships_application_revision_order",
            ),
            models.CheckConstraint(
                condition=(one_of("state", DECIDED) & Q(effective_decision__isnull=False))
                | (~one_of("state", DECIDED) & Q(effective_decision__isnull=True)),
                name="scholarships_application_decided_by_decision",
            ),
            models.CheckConstraint(
                condition=(Q(state=ApplicationState.WITHDRAWN.value) & filled("withdrawal_reason"))
                | (~Q(state=ApplicationState.WITHDRAWN.value) & Q(withdrawal_reason="")),
                name="scholarships_application_withdrawal_reason",
            ),
            models.CheckConstraint(
                condition=one_of("state", [ApplicationState.DRAFT, ApplicationState.WITHDRAWN])
                | Q(received_on__isnull=False),
                name="scholarships_application_received_once_sent",
            ),
            models.CheckConstraint(
                condition=Q(predecessor_application__isnull=True) | ~Q(predecessor_application=F("id")),
                name="scholarships_application_not_own_predecessor",
            ),
            models.CheckConstraint(
                condition=~Q(source=ApplicationSource.HISTORICAL_IMPORT.value) | filled("provenance_ref"),
                name="scholarships_application_import_provenance",
            ),
            models.CheckConstraint(
                condition=one_of("state", ApplicationState) & one_of("source", ApplicationSource),
                name="scholarships_application_known_values",
            ),
            models.CheckConstraint(condition=Q(version__gte=1), name="scholarships_application_version_positive"),
        ]
        indexes = [
            models.Index(fields=["graduate_id"], name="scholarships_app_graduate_idx"),
            models.Index(fields=["cycle", "state"], name="scholarships_app_cycle_idx"),
            models.Index(fields=["-created_at", "-id"], name="scholarships_app_newest_idx"),
        ]

    def __str__(self) -> str:
        return self.reference_code

    @property
    def facts(self) -> ApplicationFacts:
        return ApplicationFacts(
            state=ApplicationState(self.state),
            source=ApplicationSource(self.source),
            current_revision=self.current_revision,
            current_material_revision=self.current_material_revision,
            course_label=self.course_label,
            enrollment_id=self.enrollment_id,
            predecessor_id=self.predecessor_application_id,
            received_on=self.received_on,
        )

    def move_to(self, position: Position, now: datetime) -> None:
        """Take the position a rule returned and count one more version."""
        seen = shown_to_graduate(ApplicationState(self.state)), self.current_revision
        if seen != (shown_to_graduate(position.state), position.current_revision):
            self.portal_version += 1
        self.state = position.state.value
        self.current_revision = position.current_revision
        self.current_material_revision = position.current_material_revision
        self.received_on = position.received_on
        self.version += 1
        self.updated_at = now

    def count_award_change(self, now: datetime) -> None:
        self.version += 1
        self.portal_version += 1
        self.updated_at = now


class ScholarshipRevision(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    application = models.ForeignKey(ScholarshipApplication, on_delete=models.PROTECT, related_name="revisions")
    revision_number = models.PositiveIntegerField()
    kind = models.CharField(max_length=24, choices=choices(RevisionKind))
    is_material = models.BooleanField()
    course_label_snapshot = models.CharField(max_length=160)
    summary = models.CharField(max_length=500)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["application", "revision_number"], name="scholarships_revision_number"),
            models.CheckConstraint(
                condition=Q(revision_number__gte=1, revision_number__lte=MAX_REVISIONS_PER_APPLICATION),
                name="scholarships_revision_within_limit",
            ),
            models.CheckConstraint(condition=one_of("kind", RevisionKind), name="scholarships_revision_known_kind"),
        ]

    def __str__(self) -> str:
        return f"Revision {self.revision_number} of {self.application_id}"


class ApplicationChecklistItem(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    application = models.ForeignKey(ScholarshipApplication, on_delete=models.PROTECT, related_name="checklist_items")
    item_key = models.CharField(max_length=48)
    is_required = models.BooleanField(default=True)
    status = models.CharField(max_length=16, choices=choices(ChecklistStatus), default=ChecklistStatus.PENDING.value)
    evidence_ref = models.CharField(max_length=128, blank=True)
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    verified_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["application", "item_key"], name="scholarships_checklist_item_once"),
            models.CheckConstraint(
                condition=(one_of("status", SETTLED_ITEMS) & Q(verified_by__isnull=False, verified_at__isnull=False))
                | (~one_of("status", SETTLED_ITEMS) & Q(verified_by__isnull=True, verified_at__isnull=True)),
                name="scholarships_checklist_verifier_recorded",
            ),
            models.CheckConstraint(
                condition=one_of("status", ChecklistStatus), name="scholarships_checklist_known_status"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.item_key} ({self.status})"

    @property
    def facts(self) -> ChecklistFacts:
        return ChecklistFacts(self.item_key, self.is_required, ChecklistStatus(self.status), self.evidence_ref)

    def settle(self, status: ChecklistStatus, evidence_ref: str | None, by: AppUser, now: datetime) -> bool:
        """Take the given status and evidence, naming who settled the item. Returns whether anything changed."""
        evidence = self.evidence_ref if evidence_ref is None else evidence_ref
        if (status.value, evidence) == (self.status, self.evidence_ref):
            return False
        settled = status in SETTLED_ITEMS
        self.status, self.evidence_ref = status.value, evidence
        self.verified_by, self.verified_at = (by, now) if settled else (None, None)
        self.updated_at = now
        return True

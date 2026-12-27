from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.identity.models import AppUser
from apps.platform.db.model_checks import choices, filled, one_of
from apps.scholarships.domain.enums import AmendmentState, RubricStatus
from apps.scholarships.domain.errors import RubricSettledError
from apps.scholarships.domain.rubric import TIE_BREAKERS, Rubric
from apps.scholarships.models.cycles import ScholarshipCycle

SHA256 = r"^[0-9a-f]{64}$"


def _tie_breakers() -> list[str]:
    return list(TIE_BREAKERS)


class RubricVersion(models.Model):
    """One version of the rules a cycle's applications are scored by. Only a draft can change."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    cycle = models.ForeignKey(ScholarshipCycle, on_delete=models.PROTECT, related_name="rubrics")
    version_number = models.PositiveIntegerField()
    status = models.CharField(max_length=16, choices=choices(RubricStatus), default=RubricStatus.DRAFT.value)
    gates_ast_json = models.JSONField()
    parameters_json = models.JSONField()
    tie_breakers_json = models.JSONField(default=_tie_breakers)
    # Everyone who wrote any of it, none of whom may put it into force.
    contributor_user_ids = models.JSONField(default=list)
    rules_sha256 = models.CharField(max_length=64)
    dpia_reference_code = models.CharField(max_length=64, blank=True)
    # The approved request behind a version made after the cycle opened.
    amendment = models.OneToOneField(
        "scholarships.RubricAmendmentRequest",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="resulting_version",
    )
    # Counts edits to a draft, so one person's changes never overwrite another's unseen.
    version = models.PositiveIntegerField(default=1)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    updated_at = models.DateTimeField(default=timezone.now)
    frozen_at = models.DateTimeField(null=True, blank=True)
    frozen_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["cycle", "version_number"], name="scholarships_rubric_one_per_number"),
            models.UniqueConstraint(
                fields=["cycle"], condition=Q(status=RubricStatus.DRAFT.value), name="scholarships_rubric_one_draft"
            ),
            models.UniqueConstraint(
                fields=["cycle"], condition=Q(status=RubricStatus.FROZEN.value), name="scholarships_rubric_one_in_force"
            ),
            models.CheckConstraint(
                condition=Q(version_number__gte=1, version__gte=1), name="scholarships_rubric_counted"
            ),
            models.CheckConstraint(condition=one_of("status", RubricStatus), name="scholarships_rubric_known_status"),
            models.CheckConstraint(
                condition=Q(status=RubricStatus.DRAFT.value, frozen_at__isnull=True, frozen_by__isnull=True)
                | (
                    Q(frozen_at__isnull=False, frozen_by__isnull=False)
                    & ~Q(status=RubricStatus.DRAFT.value)
                    & filled("dpia_reference_code")
                ),
                name="scholarships_rubric_frozen_by_someone",
            ),
            models.CheckConstraint(condition=Q(rules_sha256__regex=SHA256), name="scholarships_rubric_digest"),
        ]

    def __str__(self) -> str:
        return f"Rubric version {self.version_number} of cycle {self.cycle_id} ({self.status})"

    @property
    def rubric(self) -> Rubric:
        return Rubric.read(self.gates_ast_json, self.parameters_json)

    @property
    def contributors(self) -> frozenset[uuid.UUID]:
        return frozenset(uuid.UUID(item) for item in self.contributor_user_ids)

    def set_rules(self, gates: Mapping[str, Any], parameters: Sequence[Mapping[str, Any]], digest: str) -> None:
        self.gates_ast_json, self.parameters_json, self.rules_sha256 = gates, list(parameters), digest

    def edited(self, by: AppUser, now: datetime) -> None:
        if self.status != RubricStatus.DRAFT.value:
            raise RubricSettledError()
        self.contributor_user_ids = sorted({*self.contributor_user_ids, str(by.pk)})
        self.version += 1
        self.updated_at = now

    def freeze(self, by: AppUser, now: datetime) -> None:
        if self.status != RubricStatus.DRAFT.value:
            raise RubricSettledError()
        self.status = RubricStatus.FROZEN.value
        self.frozen_by, self.frozen_at, self.updated_at = by, now, now

    def supersede(self, now: datetime) -> None:
        if self.status != RubricStatus.FROZEN.value:
            raise RubricSettledError("Only the rules in force can be replaced.")
        self.status = RubricStatus.SUPERSEDED.value
        self.updated_at = now


class RubricAmendmentRequest(models.Model):
    """New rules proposed for a cycle that has already opened. They take effect when a second person approves."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    cycle = models.ForeignKey(ScholarshipCycle, on_delete=models.PROTECT, related_name="rubric_amendments")
    # The rules it was written against. Once others are in force it can no longer be approved.
    base_version = models.ForeignKey(RubricVersion, on_delete=models.PROTECT, related_name="+")
    state = models.CharField(max_length=16, choices=choices(AmendmentState), default=AmendmentState.PROPOSED.value)
    board_justification = models.TextField(max_length=2000)
    dpia_reference_code = models.CharField(max_length=64)
    proposed_gates_ast_json = models.JSONField()
    proposed_parameters_json = models.JSONField()
    # How many results would change, kept from anyone with a conflict of interest in the cycle: together with a rank
    # they know, it would tell them where an application they may not see stands.
    impact_summary_json = models.JSONField(default=dict)
    proposed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    proposed_at = models.DateTimeField(default=timezone.now, editable=False)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=filled("board_justification") & filled("dpia_reference_code"),
                name="scholarships_amendment_explained",
            ),
            models.CheckConstraint(
                condition=Q(state=AmendmentState.PROPOSED.value, approved_by__isnull=True, approved_at__isnull=True)
                | Q(state=AmendmentState.APPROVED.value, approved_by__isnull=False, approved_at__isnull=False),
                name="scholarships_amendment_approved_by_someone",
            ),
            models.CheckConstraint(
                condition=Q(approved_by__isnull=True) | ~Q(approved_by=models.F("proposed_by")),
                name="scholarships_amendment_two_people",
            ),
        ]
        indexes = [models.Index(fields=["cycle", "-proposed_at"], name="scholarships_amend_recent")]

    def __str__(self) -> str:
        return f"Rubric amendment {self.id} ({self.state})"

    def approve(self, by: AppUser, now: datetime) -> None:
        self.state = AmendmentState.APPROVED.value
        self.approved_by, self.approved_at = by, now
        self.version += 1

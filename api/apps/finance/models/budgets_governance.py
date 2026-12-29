from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from django.conf import settings
from django.db import models
from django.db.models import F, Q

from apps.finance.domain import budget_governance as governance
from apps.finance.domain.budget_governance import (
    BudgetHierarchyLevel,
    BudgetStatus,
    LineFigures,
    OverrideStatus,
    VirementStatus,
    VirementTier,
)
from apps.finance.domain.enums import BudgetCategory
from apps.finance.domain.errors import InvalidTransitionError
from apps.finance.domain.rules import MAX_MINOR, MAX_TEXT, local_day
from apps.identity.models import AppUser
from apps.platform.db.model_checks import choices, filled, one_of
from apps.platform.domain.money import Currency
from apps.platform.records import VersionedRecord
from apps.workspaces.models import CommitteeMotion, CommitteeWorkspace, CrossCommitteeCollaborationLink

_BY_MOTION = Q(ratified_motion__isnull=False)


def _motion_used_once(name: str) -> models.UniqueConstraint:
    """Within one table. The database refuses a motion that another of these tables already names."""
    return models.UniqueConstraint(fields=["ratified_motion"], condition=_BY_MOTION, name=name)


def _amount_in_range(name: str) -> models.CheckConstraint:
    return models.CheckConstraint(condition=Q(amount_minor__gt=0, amount_minor__lte=MAX_MINOR), name=name)


def _person(**extra: Any) -> models.ForeignKey[Any, Any]:
    return models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", **extra)


class Budget(VersionedRecord):
    """What one committee may commit in one currency over one period. Its treasurer prepares it, and it takes effect
    once somebody else records the motion that adopted it."""

    workspace = models.ForeignKey(CommitteeWorkspace, on_delete=models.PROTECT, related_name="budgets")
    parent = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="children")
    hierarchy_level = models.CharField(max_length=24, choices=choices(BudgetHierarchyLevel))
    # The cycle, event or school it is for, at the levels that have one.
    subject_id = models.UUIDField(null=True, blank=True)
    title = models.CharField(max_length=governance.MAX_TITLE)
    currency = models.CharField(max_length=3, choices=choices(Currency))
    starts_on = models.DateField()
    ends_on = models.DateField()
    minor_virement_max_minor = models.BigIntegerField(default=0)
    status = models.CharField(max_length=24, choices=choices(BudgetStatus), default=BudgetStatus.DRAFT.value)
    prepared_by = _person()
    submitted_by = _person(null=True, blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    ratified_by = _person(null=True, blank=True)
    ratified_at = models.DateTimeField(null=True, blank=True)
    ratified_motion = models.ForeignKey(
        CommitteeMotion, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=one_of("hierarchy_level", BudgetHierarchyLevel)
                & one_of("status", BudgetStatus)
                & one_of("currency", Currency),
                name="finance_budget_known_values",
            ),
            models.CheckConstraint(condition=filled("title"), name="finance_budget_title_present"),
            models.CheckConstraint(condition=Q(ends_on__gte=F("starts_on")), name="finance_budget_ends_after_start"),
            models.CheckConstraint(
                condition=Q(minor_virement_max_minor__gte=0, minor_virement_max_minor__lte=MAX_MINOR),
                name="finance_budget_minor_limit_in_range",
            ),
            models.CheckConstraint(
                condition=(one_of("hierarchy_level", governance.NAMES_A_SUBJECT) & Q(subject_id__isnull=False))
                | (~one_of("hierarchy_level", governance.NAMES_A_SUBJECT) & Q(subject_id__isnull=True)),
                name="finance_budget_names_its_subject",
            ),
            models.CheckConstraint(
                condition=Q(
                    status=BudgetStatus.DRAFT.value,
                    submitted_by__isnull=True,
                    submitted_at__isnull=True,
                    ratified_by__isnull=True,
                    ratified_at__isnull=True,
                    ratified_motion__isnull=True,
                )
                | Q(
                    status=BudgetStatus.PENDING_RATIFICATION.value,
                    submitted_by__isnull=False,
                    submitted_at__isnull=False,
                    ratified_by__isnull=True,
                    ratified_at__isnull=True,
                    ratified_motion__isnull=True,
                )
                | Q(
                    status__in=[BudgetStatus.ACTIVE.value, BudgetStatus.FROZEN.value, BudgetStatus.CLOSED.value],
                    submitted_by__isnull=False,
                    submitted_at__isnull=False,
                    ratified_by__isnull=False,
                    ratified_at__isnull=False,
                    ratified_motion__isnull=False,
                ),
                name="finance_budget_state_recorded",
            ),
            models.CheckConstraint(
                condition=Q(ratified_by__isnull=True)
                | (~Q(ratified_by=F("submitted_by")) & ~Q(ratified_by=F("prepared_by"))),
                name="finance_budget_ratified_by_another",
            ),
            models.UniqueConstraint(fields=["id", "currency"], name="finance_budget_id_currency"),
            _motion_used_once("finance_budget_motion_once"),
        ]
        indexes = [models.Index(fields=["workspace", "-created_at", "-id"], name="finance_budget_by_committee")]

    def __str__(self) -> str:
        return f"Budget {self.id}"

    def _move(self, target: BudgetStatus) -> None:
        self.status = governance.move_budget(BudgetStatus(self.status), target).value

    def require_draft(self) -> None:
        if self.status != BudgetStatus.DRAFT:
            raise InvalidTransitionError("Only a draft budget can be changed. Send it back to draft first.")

    def submit(self, by: AppUser, now: datetime) -> None:
        self._move(BudgetStatus.PENDING_RATIFICATION)
        self.submitted_by, self.submitted_at = by, now
        self.save_revision(("status", "submitted_by", "submitted_at"), now)

    def return_to_draft(self, now: datetime) -> None:
        self._move(BudgetStatus.DRAFT)
        self.submitted_by, self.submitted_at = None, None
        self.save_revision(("status", "submitted_by", "submitted_at"), now)

    def ratify(self, by: AppUser, motion: CommitteeMotion, now: datetime) -> None:
        self._move(BudgetStatus.ACTIVE)
        self.ratified_by, self.ratified_at, self.ratified_motion = by, now, motion
        self.save_revision(("status", "ratified_by", "ratified_at", "ratified_motion"), now)

    def require_spendable(self, now: datetime) -> None:
        governance.require_spendable(BudgetStatus(self.status), self.starts_on, self.ends_on, local_day(now))


class BudgetLine(VersionedRecord):
    """One ceiling. Reserved and spent money together never pass what was approved and any agreed override."""

    budget = models.ForeignKey(Budget, on_delete=models.PROTECT, related_name="lines")
    position = models.PositiveSmallIntegerField()
    category = models.CharField(max_length=16, choices=choices(BudgetCategory))
    description = models.CharField(max_length=MAX_TEXT)
    currency = models.CharField(max_length=3, choices=choices(Currency))
    # Counts towards the share of restricted money that may go to running costs.
    is_admin_overhead = models.BooleanField(default=False)
    original_approved_minor = models.BigIntegerField()
    approved_minor = models.BigIntegerField()
    variance_override_minor = models.BigIntegerField(default=0)
    encumbered_minor = models.BigIntegerField(default=0)
    disbursed_minor = models.BigIntegerField(default=0)
    cumulative_virement_out_minor = models.BigIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["budget", "position"], name="finance_budgetline_position"),
            models.UniqueConstraint(fields=["id", "currency"], name="finance_budgetline_id_currency"),
            models.CheckConstraint(
                condition=one_of("category", BudgetCategory) & one_of("currency", Currency),
                name="finance_budgetline_known_values",
            ),
            models.CheckConstraint(condition=filled("description"), name="finance_budgetline_described"),
            models.CheckConstraint(
                condition=Q(
                    original_approved_minor__gt=0,
                    original_approved_minor__lte=MAX_MINOR,
                    approved_minor__gte=0,
                    approved_minor__lte=MAX_MINOR,
                    variance_override_minor__gte=0,
                    variance_override_minor__lte=MAX_MINOR,
                    encumbered_minor__gte=0,
                    disbursed_minor__gte=0,
                    cumulative_virement_out_minor__gte=0,
                ),
                name="finance_budgetline_amounts_in_range",
            ),
            models.CheckConstraint(
                condition=Q(
                    encumbered_minor__lte=F("approved_minor") + F("variance_override_minor") - F("disbursed_minor")
                ),
                name="finance_budgetline_within_ceiling",
            ),
        ]

    def __str__(self) -> str:
        return f"BudgetLine {self.id}"

    @property
    def figures(self) -> LineFigures:
        return LineFigures(
            original_approved_minor=self.original_approved_minor,
            approved_minor=self.approved_minor,
            variance_override_minor=self.variance_override_minor,
            encumbered_minor=self.encumbered_minor,
            disbursed_minor=self.disbursed_minor,
            cumulative_virement_out_minor=self.cumulative_virement_out_minor,
        )

    def _set(self, values: Mapping[str, int], now: datetime) -> None:
        self.save_revision(self.apply(values), now)

    def reserve(self, amount_minor: int, now: datetime) -> None:
        self.figures.require_headroom(amount_minor)
        self._set({"encumbered_minor": self.encumbered_minor + amount_minor}, now)

    def free(self, amount_minor: int, now: datetime) -> None:
        self._set({"encumbered_minor": self.encumbered_minor - amount_minor}, now)

    def spend_reserved(self, amount_minor: int, now: datetime) -> None:
        self._set(
            {
                "encumbered_minor": self.encumbered_minor - amount_minor,
                "disbursed_minor": self.disbursed_minor + amount_minor,
            },
            now,
        )

    def allow_override(self, amount_minor: int, now: datetime) -> None:
        governance.check_override(self.figures, amount_minor)
        self._set({"variance_override_minor": self.variance_override_minor + amount_minor}, now)

    def give_to(self, target: BudgetLine, amount_minor: int, now: datetime) -> None:
        remaining, received = governance.after_virement(self.figures, target.figures, amount_minor)
        self._set(
            {
                "approved_minor": remaining,
                "cumulative_virement_out_minor": self.cumulative_virement_out_minor + amount_minor,
            },
            now,
        )
        target._set({"approved_minor": received}, now)


class BudgetVarianceOverrideApproval(VersionedRecord):
    """Leave for one line to pass what was approved for it: asked for by one officer, given by another."""

    budget_line = models.ForeignKey(BudgetLine, on_delete=models.PROTECT, related_name="overrides")
    amount_minor = models.BigIntegerField()
    reason = models.CharField(max_length=MAX_TEXT)
    status = models.CharField(max_length=16, choices=choices(OverrideStatus), default=OverrideStatus.REQUESTED.value)
    requested_by = _person()
    approved_by = _person(null=True, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    ratified_motion = models.ForeignKey(
        CommitteeMotion, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        constraints = [
            _amount_in_range("finance_override_amount_in_range"),
            models.CheckConstraint(condition=filled("reason"), name="finance_override_reason_present"),
            models.CheckConstraint(
                condition=Q(
                    status=OverrideStatus.REQUESTED.value,
                    approved_by__isnull=True,
                    approved_at__isnull=True,
                    ratified_motion__isnull=True,
                )
                | Q(status=OverrideStatus.APPROVED.value, approved_by__isnull=False, approved_at__isnull=False),
                name="finance_override_state_recorded",
            ),
            models.CheckConstraint(
                condition=Q(approved_by__isnull=True) | ~Q(approved_by=F("requested_by")),
                name="finance_override_approved_by_another",
            ),
            _motion_used_once("finance_override_motion_once"),
        ]
        indexes = [models.Index(fields=["budget_line", "-created_at", "-id"], name="finance_override_by_line")]

    def __str__(self) -> str:
        return f"BudgetVarianceOverrideApproval {self.id}"

    def approve(self, by: AppUser, motion: CommitteeMotion | None, now: datetime) -> None:
        if self.status != OverrideStatus.REQUESTED:
            raise InvalidTransitionError("This override has already been approved.")
        self.status = OverrideStatus.APPROVED.value
        self.approved_by, self.approved_at, self.ratified_motion = by, now, motion
        self.save_revision(("status", "approved_by", "approved_at", "ratified_motion"), now)


class BudgetVirement(VersionedRecord):
    """Approved money moved from one line's ceiling to another's. No cash moves with it."""

    source_line = models.ForeignKey(BudgetLine, on_delete=models.PROTECT, related_name="virements_out")
    target_line = models.ForeignKey(BudgetLine, on_delete=models.PROTECT, related_name="virements_in")
    source_workspace = models.ForeignKey(CommitteeWorkspace, on_delete=models.PROTECT, related_name="+")
    target_workspace = models.ForeignKey(CommitteeWorkspace, on_delete=models.PROTECT, related_name="+")
    amount_minor = models.BigIntegerField()
    reason = models.CharField(max_length=MAX_TEXT)
    tier = models.CharField(max_length=16, choices=choices(VirementTier))
    status = models.CharField(max_length=16, choices=choices(VirementStatus), default=VirementStatus.PROPOSED.value)
    proposed_by = _person()
    approved_by = _person(null=True, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    ratified_motion = models.ForeignKey(
        CommitteeMotion, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    collaboration_link = models.ForeignKey(
        CrossCommitteeCollaborationLink, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    accepted_by = _person(null=True, blank=True)
    accepted_at = models.DateTimeField(null=True, blank=True)
    executed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            _amount_in_range("finance_virement_amount_in_range"),
            models.CheckConstraint(
                condition=one_of("tier", VirementTier) & one_of("status", VirementStatus),
                name="finance_virement_known_values",
            ),
            models.CheckConstraint(condition=filled("reason"), name="finance_virement_reason_present"),
            models.CheckConstraint(
                condition=~Q(source_line=F("target_line")), name="finance_virement_between_two_lines"
            ),
            models.CheckConstraint(
                condition=(Q(tier=VirementTier.CROSS_COMMITTEE.value) & ~Q(source_workspace=F("target_workspace")))
                | (~Q(tier=VirementTier.CROSS_COMMITTEE.value) & Q(source_workspace=F("target_workspace"))),
                name="finance_virement_tier_fits_committees",
            ),
            models.CheckConstraint(
                condition=(Q(approved_by__isnull=True) | ~Q(approved_by=F("proposed_by")))
                & (Q(accepted_by__isnull=True) | (~Q(accepted_by=F("proposed_by")) & ~Q(accepted_by=F("approved_by")))),
                name="finance_virement_agreed_by_others",
            ),
            models.CheckConstraint(
                condition=Q(
                    status=VirementStatus.PROPOSED.value,
                    approved_by__isnull=True,
                    approved_at__isnull=True,
                    ratified_motion__isnull=True,
                    accepted_by__isnull=True,
                    accepted_at__isnull=True,
                    executed_at__isnull=True,
                )
                | Q(
                    status=VirementStatus.SOURCE_APPROVED.value,
                    tier=VirementTier.CROSS_COMMITTEE.value,
                    approved_by__isnull=False,
                    approved_at__isnull=False,
                    ratified_motion__isnull=False,
                    accepted_by__isnull=True,
                    accepted_at__isnull=True,
                    executed_at__isnull=True,
                )
                | Q(
                    status=VirementStatus.EXECUTED.value,
                    approved_by__isnull=False,
                    approved_at__isnull=False,
                    executed_at__isnull=False,
                ),
                name="finance_virement_steps_in_order",
            ),
            _motion_used_once("finance_virement_motion_once"),
        ]
        indexes = [
            models.Index(fields=["source_workspace", "-created_at", "-id"], name="finance_virement_by_source"),
            models.Index(fields=["target_workspace", "-created_at", "-id"], name="finance_virement_by_target"),
            models.Index(fields=["source_line"], name="finance_virement_out"),
            models.Index(fields=["target_line"], name="finance_virement_in"),
        ]

    def __str__(self) -> str:
        return f"BudgetVirement {self.id}"

    def require(self, status: VirementStatus) -> None:
        if self.status != status:
            raise InvalidTransitionError(
                "This virement has already been carried out."
                if self.status == VirementStatus.EXECUTED
                else "This virement is not waiting for this step."
            )

    def approve(self, by: AppUser, tier: VirementTier, motion: CommitteeMotion | None, now: datetime) -> None:
        """The committee that gives the money up agrees. Between two committees the other one still has to accept.

        ``tier`` is what the move needs by now, which can be more than when it was proposed."""
        self.require(VirementStatus.PROPOSED)
        self.tier, self.approved_by, self.approved_at, self.ratified_motion = tier.value, by, now, motion
        if self.tier == VirementTier.CROSS_COMMITTEE:
            self.status = VirementStatus.SOURCE_APPROVED.value
        else:
            self.status, self.executed_at = VirementStatus.EXECUTED.value, now
        self.save_revision(("tier", "status", "approved_by", "approved_at", "ratified_motion", "executed_at"), now)

    def accept(self, by: AppUser, link: CrossCommitteeCollaborationLink, now: datetime) -> None:
        self.require(VirementStatus.SOURCE_APPROVED)
        self.accepted_by, self.accepted_at, self.collaboration_link = by, now, link
        self.status, self.executed_at = VirementStatus.EXECUTED.value, now
        self.save_revision(("status", "accepted_by", "accepted_at", "collaboration_link", "executed_at"), now)

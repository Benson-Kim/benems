from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.beneficiaries.models import Beneficiary
from apps.identity.domain.roles import ScopeType, SensitivityTier
from apps.identity.models import RoleGrant, ScopeNode
from apps.platform.db.model_checks import choices, filled, one_of
from apps.platform.records import ArchivableRecord, VersionedRecord, archive_state_is_consistent
from apps.schools.models import School
from apps.workspaces.domain.offices import MIN_QUORUM, GovernanceKind, Office
from apps.workspaces.domain.quorum import Choice, MotionCategory, MotionStatus, Threshold
from apps.workspaces.domain.sharing import (
    MAX_LINK_DAYS,
    AccessMode,
    ContactChannel,
    LinkKind,
    LinkStatus,
    PinnableType,
    ResourceType,
    WindowState,
)

MAX_NOTE = 1000
CODE_PATTERN = r"^[A-Z][A-Z0-9]*(-[A-Z0-9]+)*$"
SLUG_PATTERN = r"^[a-z0-9]+(-[a-z0-9]+)*$"


class CommitteeWorkspace(ArchivableRecord):
    """A committee's own space. Its key is also the key of its registered scope, so a grant's scope_id can be
    compared with any workspace_id column directly."""

    id = models.UUIDField(primary_key=True, editable=False)
    scope_kind = models.CharField(max_length=32, default=ScopeType.COMMITTEE.value, editable=False)
    code = models.CharField(max_length=32, unique=True)
    slug = models.CharField(max_length=64, unique=True)
    name = models.CharField(max_length=ScopeNode.name.field.max_length)
    governance_kind = models.CharField(max_length=32, choices=choices(GovernanceKind))
    parent_workspace = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, editable=False, related_name="working_groups"
    )
    charter_summary = models.CharField(max_length=2000, blank=True)
    quorum_count = models.PositiveSmallIntegerField(default=MIN_QUORUM)
    requires_dual_control_finance = models.BooleanField(default=True)
    is_safeguarding_compartment = models.BooleanField(default=False, editable=False)
    default_sensitivity_tier = models.CharField(
        max_length=16, choices=choices(SensitivityTier), default=SensitivityTier.STANDARD.value
    )
    mandate_valid_until = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(scope_kind=ScopeType.COMMITTEE.value), name="workspaces_workspace_scope_kind"
            ),
            models.CheckConstraint(
                condition=one_of("governance_kind", GovernanceKind), name="workspaces_workspace_known_kind"
            ),
            models.CheckConstraint(condition=Q(code__regex=CODE_PATTERN), name="workspaces_workspace_code_shape"),
            models.CheckConstraint(condition=Q(slug__regex=SLUG_PATTERN), name="workspaces_workspace_slug_shape"),
            models.CheckConstraint(condition=filled("name"), name="workspaces_workspace_name_present"),
            models.CheckConstraint(
                condition=Q(quorum_count__gte=MIN_QUORUM), name="workspaces_workspace_quorum_minimum"
            ),
            models.CheckConstraint(
                condition=(
                    Q(governance_kind=GovernanceKind.WORKING_GROUP.value)
                    & Q(parent_workspace__isnull=False, mandate_valid_until__isnull=False)
                    & ~Q(parent_workspace=F("id"))
                )
                | (
                    ~Q(governance_kind=GovernanceKind.WORKING_GROUP.value)
                    & Q(parent_workspace__isnull=True, mandate_valid_until__isnull=True)
                ),
                name="workspaces_workspace_working_group_rules",
            ),
            models.CheckConstraint(
                condition=~Q(governance_kind=GovernanceKind.BOARD.value) | Q(requires_dual_control_finance=True),
                name="workspaces_workspace_board_dual_control",
            ),
            models.CheckConstraint(
                condition=Q(is_safeguarding_compartment=False)
                | Q(default_sensitivity_tier=SensitivityTier.SAFEGUARDING.value),
                name="workspaces_workspace_compartment_tier",
            ),
            models.CheckConstraint(
                condition=one_of("default_sensitivity_tier", SensitivityTier), name="workspaces_workspace_known_tier"
            ),
            archive_state_is_consistent("workspaces_workspace_archive_consistent"),
        ]
        indexes = [models.Index(fields=["name", "id"], name="workspaces_workspace_name_idx")]

    def __str__(self) -> str:
        return self.name

    def has_ended(self, now: datetime) -> bool:
        """Whether a working group is past its mandate, which also ended every seat on it."""
        return self.mandate_valid_until is not None and self.mandate_valid_until <= now


class CommitteeMembership(models.Model):
    """Someone's office on a committee, tied to the one grant that gives them access to it."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    role_grant = models.OneToOneField(RoleGrant, on_delete=models.PROTECT, related_name="committee_membership")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="committee_memberships")
    workspace = models.ForeignKey(CommitteeWorkspace, on_delete=models.PROTECT, related_name="memberships")
    scope_kind = models.CharField(max_length=32, default=ScopeType.COMMITTEE.value, editable=False)
    office = models.CharField(max_length=16, choices=choices(Office))
    voting_member = models.BooleanField(default=True)
    appointed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    seconded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    appointment_note = models.CharField(max_length=MAX_NOTE, blank=True)
    removal_note = models.CharField(max_length=MAX_NOTE, blank=True)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    ended_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(scope_kind=ScopeType.COMMITTEE.value), name="workspaces_membership_scope_kind"
            ),
            models.CheckConstraint(condition=one_of("office", Office), name="workspaces_membership_known_office"),
            models.CheckConstraint(
                condition=~Q(office=Office.OBSERVER.value) | Q(voting_member=False),
                name="workspaces_membership_observer_no_vote",
            ),
            models.CheckConstraint(
                condition=~Q(appointed_by=F("user")), name="workspaces_membership_not_self_appointed"
            ),
            models.CheckConstraint(
                condition=Q(seconded_by__isnull=True) | (~Q(seconded_by=F("user")) & ~Q(seconded_by=F("appointed_by"))),
                name="workspaces_membership_seconded_by_another",
            ),
            models.CheckConstraint(
                condition=Q(ended_at__isnull=True) | Q(ended_at__gte=F("created_at")),
                name="workspaces_membership_ends_after_start",
            ),
            models.UniqueConstraint(
                fields=["workspace", "user"],
                condition=Q(ended_at__isnull=True),
                name="workspaces_membership_one_active",
            ),
            models.UniqueConstraint(
                fields=["workspace"],
                condition=Q(ended_at__isnull=True, office=Office.CHAIR.value),
                name="workspaces_membership_one_chair",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.office} {self.id}"


class WorkspaceResourcePin(models.Model):
    """One record of a committee that an external guest may open."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    grant = models.ForeignKey(RoleGrant, on_delete=models.PROTECT, related_name="resource_pins")
    workspace = models.ForeignKey(CommitteeWorkspace, on_delete=models.PROTECT, related_name="resource_pins")
    resource_type = models.CharField(max_length=32, choices=choices(PinnableType))
    resource_id = models.UUIDField()
    access_mode = models.CharField(max_length=8, choices=choices(AccessMode), default=AccessMode.READ.value)
    pinned_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "workspaces_resourcepin"
        constraints = [
            models.CheckConstraint(condition=one_of("resource_type", PinnableType), name="workspaces_pin_known_type"),
            models.CheckConstraint(
                condition=Q(access_mode=AccessMode.READ.value)
                | Q(
                    access_mode=AccessMode.WRITE.value,
                    resource_type=ResourceType.SCHOOL_ACTIVITY_WINDOW.value,
                ),
                name="workspaces_pin_known_mode",
            ),
            models.UniqueConstraint(
                fields=["grant", "resource_type", "resource_id"],
                condition=Q(revoked_at__isnull=True),
                name="workspaces_pin_one_active",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.resource_type} {self.resource_id}"


class CrossCommitteeCollaborationLink(VersionedRecord):
    """One record that a committee lets one other committee see, or an agreement between the two to talk.

    It never reaches further: what a committee sees through a link is not its own to share."""

    link_type = models.CharField(max_length=16, choices=choices(LinkKind))
    source_committee = models.ForeignKey(CommitteeWorkspace, on_delete=models.PROTECT, related_name="links_given")
    target_committee = models.ForeignKey(CommitteeWorkspace, on_delete=models.PROTECT, related_name="links_received")
    resource_type = models.CharField(max_length=32, choices=choices(ResourceType), blank=True)
    resource_id = models.UUIDField(null=True, blank=True)
    purpose = models.CharField(max_length=MAX_NOTE)
    status = models.CharField(max_length=16, choices=choices(LinkStatus), default=LinkStatus.PROPOSED.value)
    proposed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    approved_by_source = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    accepted_by_target = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    expires_at = models.DateTimeField()
    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    revoked_at = models.DateTimeField(null=True, blank=True)
    revocation_reason = models.CharField(max_length=MAX_NOTE, blank=True)

    class Meta:
        db_table = "workspaces_crosscommitteelink"
        constraints = [
            models.CheckConstraint(
                condition=~Q(source_committee=F("target_committee")), name="workspaces_link_two_committees"
            ),
            models.CheckConstraint(
                condition=(
                    Q(link_type=LinkKind.RESOURCE.value, resource_id__isnull=False)
                    & one_of("resource_type", ResourceType)
                )
                | Q(link_type=LinkKind.JOINT_CHANNEL.value, resource_type="", resource_id__isnull=True),
                name="workspaces_link_names_its_resource",
            ),
            models.CheckConstraint(
                condition=Q(expires_at__gt=F("created_at"))
                & Q(expires_at__lte=F("created_at") + timedelta(days=MAX_LINK_DAYS)),
                name="workspaces_link_time_bounded",
            ),
            models.CheckConstraint(
                condition=(Q(approved_by_source__isnull=True) | ~Q(approved_by_source=F("proposed_by")))
                & (
                    Q(accepted_by_target__isnull=True)
                    | (~Q(accepted_by_target=F("proposed_by")) & ~Q(accepted_by_target=F("approved_by_source")))
                ),
                name="workspaces_link_three_people",
            ),
            models.CheckConstraint(
                condition=Q(
                    status=LinkStatus.PROPOSED.value, approved_by_source__isnull=True, accepted_by_target__isnull=True
                )
                | Q(
                    status=LinkStatus.SOURCE_APPROVED.value,
                    approved_by_source__isnull=False,
                    accepted_by_target__isnull=True,
                )
                | Q(
                    status=LinkStatus.ACTIVE.value,
                    approved_by_source__isnull=False,
                    accepted_by_target__isnull=False,
                )
                | Q(status=LinkStatus.REVOKED.value),
                name="workspaces_link_steps_in_order",
            ),
            models.CheckConstraint(
                condition=Q(status=LinkStatus.REVOKED.value, revoked_at__isnull=False, revoked_by__isnull=False)
                | (~Q(status=LinkStatus.REVOKED.value) & Q(revoked_at__isnull=True, revoked_by__isnull=True)),
                name="workspaces_link_revocation_recorded",
            ),
            models.CheckConstraint(condition=filled("purpose"), name="workspaces_link_purpose_present"),
        ]
        indexes = [
            models.Index(
                fields=["target_committee", "resource_type"],
                condition=Q(status=LinkStatus.ACTIVE.value),
                name="workspaces_link_active_idx",
            )
        ]

    def __str__(self) -> str:
        return f"{self.link_type} {self.id}"


class CommitteeMotion(VersionedRecord):
    workspace = models.ForeignKey(CommitteeWorkspace, on_delete=models.PROTECT, related_name="motions")
    title = models.CharField(max_length=200)
    body = models.TextField(max_length=8000, blank=True)
    category = models.CharField(max_length=16, choices=choices(MotionCategory), default=MotionCategory.GENERAL.value)
    threshold = models.CharField(max_length=16, choices=choices(Threshold), default=Threshold.SIMPLE.value)
    status = models.CharField(max_length=16, choices=choices(MotionStatus), default=MotionStatus.OPEN.value)
    moved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    finalized_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    finalized_at = models.DateTimeField(null=True, blank=True)
    votes_for = models.PositiveSmallIntegerField(null=True, blank=True)
    votes_against = models.PositiveSmallIntegerField(null=True, blank=True)
    votes_abstained = models.PositiveSmallIntegerField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=filled("title"), name="workspaces_motion_title_present"),
            models.CheckConstraint(
                condition=one_of("category", MotionCategory) & one_of("threshold", Threshold),
                name="workspaces_motion_known_terms",
            ),
            models.CheckConstraint(
                condition=Q(status=MotionStatus.OPEN.value, finalized_by__isnull=True, finalized_at__isnull=True)
                | Q(
                    status__in=[
                        MotionStatus.ADOPTED.value,
                        MotionStatus.REJECTED.value,
                        MotionStatus.WITHDRAWN.value,
                    ],
                    finalized_by__isnull=False,
                    finalized_at__isnull=False,
                ),
                name="workspaces_motion_decision_recorded",
            ),
            models.UniqueConstraint(fields=["id", "workspace"], name="workspaces_motion_id_workspace_unique"),
        ]
        indexes = [models.Index(fields=["workspace", "-created_at", "-id"], name="workspaces_motion_newest_idx")]

    def __str__(self) -> str:
        return self.title


class CommitteeVote(models.Model):
    """One person's vote, never changed or taken back."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    motion = models.ForeignKey(CommitteeMotion, on_delete=models.PROTECT, related_name="votes")
    workspace = models.ForeignKey(CommitteeWorkspace, on_delete=models.PROTECT, related_name="+")
    membership = models.ForeignKey(CommitteeMembership, on_delete=models.PROTECT, related_name="votes")
    voter = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    choice = models.CharField(max_length=8, choices=choices(Choice))
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=one_of("choice", Choice), name="workspaces_vote_known_choice"),
            models.UniqueConstraint(fields=["motion", "voter"], name="workspaces_vote_once"),
        ]

    def __str__(self) -> str:
        return str(self.id)


class CommitteeConflictRecusal(models.Model):
    """A member stands aside from one motion. Their vote on it does not count, whenever it was cast."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(CommitteeWorkspace, on_delete=models.PROTECT, related_name="recusals")
    motion = models.ForeignKey(CommitteeMotion, on_delete=models.PROTECT, related_name="recusals")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    declared_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    reason = models.CharField(max_length=MAX_NOTE)
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=filled("reason"), name="workspaces_recusal_reason_present"),
            models.UniqueConstraint(fields=["motion", "user"], name="workspaces_recusal_once"),
        ]

    def __str__(self) -> str:
        return str(self.id)


class SchoolActivityWindow(VersionedRecord):
    """When a committee plans to be at a school. Others see only that the school is busy then."""

    workspace = models.ForeignKey(CommitteeWorkspace, on_delete=models.PROTECT, related_name="school_windows")
    school = models.ForeignKey(School, on_delete=models.PROTECT, related_name="+")
    title = models.CharField(max_length=200)
    note = models.CharField(max_length=MAX_NOTE, blank=True)
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    state = models.CharField(max_length=16, choices=choices(WindowState), default=WindowState.PLANNED.value)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(ends_at__gt=F("starts_at")), name="workspaces_window_ends_after_start"),
            models.CheckConstraint(condition=one_of("state", WindowState), name="workspaces_window_known_state"),
            models.CheckConstraint(condition=filled("title"), name="workspaces_window_title_present"),
        ]
        indexes = [models.Index(fields=["school", "starts_at"], name="workspaces_window_school_idx")]

    def __str__(self) -> str:
        return self.title


class BeneficiaryContactLoad(models.Model):
    """A committee contacted a beneficiary on a day. Others learn only how many of a group were contacted lately."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(CommitteeWorkspace, on_delete=models.PROTECT, related_name="contact_loads")
    beneficiary = models.ForeignKey(Beneficiary, on_delete=models.PROTECT, related_name="committee_contacts")
    channel = models.CharField(max_length=16, choices=choices(ContactChannel))
    contact_on = models.DateField()
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=one_of("channel", ContactChannel), name="workspaces_contact_known_channel"
            ),
        ]
        indexes = [models.Index(fields=["beneficiary", "contact_on"], name="workspaces_contact_recent_idx")]

    def __str__(self) -> str:
        return str(self.id)

from __future__ import annotations

import uuid
from datetime import datetime

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.identity.models import AppUser
from apps.platform.domain.text import fold_label
from apps.teams.domain.enums import TeamVolunteerRole
from apps.teams.domain.rules import MAX_COUNTY, MAX_NAME, MemberFacts
from apps.teams.models._checks import ARCHIVE_EXPLAINED, choices, in_order, one_of, trimmed


class TeamMember(models.Model):
    """Someone who works with the organization. They need no account, and an account says nothing about them."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=MAX_NAME)
    # Folding case can lengthen a name.
    name_key = models.CharField(max_length=MAX_NAME * 3, editable=False)
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="team_member"
    )
    # Kept after an unlink while records name the member, who may then have no other account.
    last_user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    graduate_id = models.UUIDField(null=True, blank=True, unique=True)
    county = models.CharField(max_length=MAX_COUNTY, blank=True, default="")
    since = models.DateField(null=True, blank=True)
    active_until = models.DateField(null=True, blank=True)
    on_leave = models.BooleanField(default=False)
    version = models.PositiveIntegerField(default=1)
    archived_at = models.DateTimeField(null=True, blank=True)
    archive_reason = models.TextField(blank=True, default="")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["name_key"], condition=Q(archived_at__isnull=True), name="teams_member_one_current_name"
            ),
            models.CheckConstraint(condition=trimmed("name"), name="teams_member_name_present_and_trimmed"),
            models.CheckConstraint(condition=~Q(name_key=""), name="teams_member_name_key_present"),
            models.CheckConstraint(condition=in_order("since", "active_until"), name="teams_member_dates_in_order"),
            models.CheckConstraint(condition=ARCHIVE_EXPLAINED, name="teams_member_archive_explained"),
            models.CheckConstraint(condition=Q(version__gte=1), name="teams_member_version_positive"),
            models.CheckConstraint(
                condition=Q(user__isnull=True) | Q(last_user__isnull=False, last_user=F("user")),
                name="teams_member_account_remembered",
            ),
        ]
        indexes = [models.Index(fields=["name_key", "id"], name="teams_member_name_idx")]

    def __str__(self) -> str:
        return str(self.pk)

    @property
    def facts(self) -> MemberFacts:
        return MemberFacts(self.archived_at is not None, self.active_until, self.on_leave)

    def rename(self, name: str) -> None:
        self.name = name
        self.name_key = fold_label(name)

    def link(self, account: AppUser, by: AppUser, now: datetime) -> None:
        self.user = self.last_user = account
        self.touch(by, now)

    def unlink(self, by: AppUser, now: datetime, *, remember: bool) -> None:
        self.user = None
        if not remember:
            self.last_user = None
        self.touch(by, now)

    def archive(self, reason: str, by: AppUser, now: datetime) -> None:
        self.archived_at = now
        self.archive_reason = reason
        self.touch(by, now)

    def restore(self, by: AppUser, now: datetime) -> None:
        self.archived_at = None
        self.archive_reason = ""
        self.touch(by, now)

    def touch(self, by: AppUser, now: datetime) -> None:
        self.version += 1
        self.updated_by = by
        self.updated_at = now


class TeamMemberVolunteerRole(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    member = models.ForeignKey(TeamMember, on_delete=models.CASCADE, related_name="volunteer_roles")
    role = models.CharField(max_length=32, choices=choices(TeamVolunteerRole))

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["member", "role"], name="teams_volunteer_role_once"),
            models.CheckConstraint(condition=one_of("role", TeamVolunteerRole), name="teams_volunteer_role_known"),
        ]

    def __str__(self) -> str:
        return f"{self.member_id}:{self.role}"

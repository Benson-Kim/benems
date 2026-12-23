from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, ClassVar

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.db import models
from django.db.models import F, Q, Value
from django.db.models.functions import Coalesce, Lower, Trim
from django.utils import timezone

from apps.identity.domain.roles import (
    ORGANIZATION_SCOPE_FORBIDDEN_ROLES,
    RETREAT_SCOPES,
    ROLE_CHOICES,
    SCOPE_CHOICES,
    TIER_CHOICES,
    Role,
    ScopeType,
    SensitivityTier,
)
from apps.platform.domain.errors import ConflictError, PermissionDeniedError, ValidationError

NIL_UUID = uuid.UUID(int=0)


@dataclass(frozen=True, slots=True)
class SessionLimits:
    idle: timedelta
    absolute: timedelta


PRIVILEGED_SESSION_LIMITS = SessionLimits(idle=timedelta(minutes=20), absolute=timedelta(hours=8))
STANDARD_SESSION_LIMITS = SessionLimits(idle=timedelta(hours=1), absolute=timedelta(hours=24))
# last_seen_at is written at most this often, so an active session does not write on every request.
LAST_SEEN_WRITE_INTERVAL = timedelta(seconds=60)


def normalize_email_address(email: str) -> str:
    """The whole address is lower-cased, so one mailbox can never hold two accounts."""
    return email.strip().lower()


__all__ = [
    "ORGANIZATION_SCOPE_FORBIDDEN_ROLES",
    "AccessRequest",
    "AppUser",
    "Invitation",
    "MfaRecoveryRequest",
    "Role",
    "RoleGrant",
    "ScopeNode",
    "ScopeType",
    "SensitivityTier",
    "UserSession",
]

_DESCENDANTS_ONLY_ON_EVENTS = Q(include_descendants=False) | Q(scope_type=ScopeType.EVENT.value)
_RETREAT_SCOPE_VALUES = sorted(scope.value for scope in RETREAT_SCOPES)
# A retreat grant points at a registered retreat, whose event the registry knows. Where the database
# supports it, (scope_id, scope_type) is also a key into ScopeNode (id, kind); see migration 0004.
_RETREATS_NAME_A_REGISTERED_SCOPE = ~Q(scope_type__in=_RETREAT_SCOPE_VALUES) | Q(scope_id__isnull=False)
_NO_SCOPE_ID_ON_ORGANIZATION = ~Q(scope_type=ScopeType.ORGANIZATION.value) | Q(scope_id__isnull=True)
_KNOWN_SCOPE_TYPE = Q(scope_type__in=sorted(scope.value for scope in ScopeType))


class AppUserManager(BaseUserManager["AppUser"]):
    use_in_migrations = True

    def _create_user(self, email: str, password: str | None, **extra_fields: Any) -> AppUser:
        if not email or not email.strip():
            raise ValueError("An email address is required.")
        user = self.model(email=normalize_email_address(email), **extra_fields)
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.save(using=self._db)
        return user

    def create_user(self, email: str, password: str | None = None, **extra_fields: Any) -> AppUser:
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra_fields)

    def create_superuser(self, email: str, password: str | None = None, **extra_fields: Any) -> AppUser:
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        if extra_fields.get("is_staff") is not True or extra_fields.get("is_superuser") is not True:
            raise ValueError("A superuser needs is_staff=True and is_superuser=True.")
        return self._create_user(email, password, **extra_fields)


class AppUser(AbstractBaseUser, PermissionsMixin):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(max_length=254, unique=True)
    display_name = models.CharField(max_length=150, blank=True)
    member_id = models.CharField(max_length=64, blank=True)
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    # Bumped on every grant, role or security change; sessions on an older revision are refused.
    authorization_revision = models.PositiveIntegerField(default=1)
    requires_passkey = models.BooleanField(default=False)
    must_enroll_mfa = models.BooleanField(default=True)
    mfa_enrolled_at = models.DateTimeField(null=True, blank=True)
    # Set when a restore cannot prove the account's controls are current; sign-in fails closed.
    recovery_pending = models.BooleanField(default=False)
    deactivated_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    updated_at = models.DateTimeField(auto_now=True)

    objects: ClassVar[AppUserManager] = AppUserManager()

    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS: ClassVar[list[str]] = []

    class Meta:
        constraints = [
            models.UniqueConstraint(Lower("email"), name="identity_appuser_email_ci_unique"),
            models.CheckConstraint(condition=Q(email=Lower("email")), name="identity_appuser_email_lowercase"),
            models.CheckConstraint(
                condition=Q(authorization_revision__gte=1), name="identity_appuser_auth_revision_positive"
            ),
        ]

    def __str__(self) -> str:
        return self.email

    def bump_authorization_revision(self) -> None:
        """Invalidate every session on the current revision; atomic in SQL so concurrent bumps are not lost."""
        type(self).objects.filter(pk=self.pk).update(authorization_revision=F("authorization_revision") + 1)
        self.refresh_from_db(fields=["authorization_revision"])

    def mfa_authenticator_types(self) -> frozenset[str]:
        """Authenticator types that meet this account's MFA requirement."""
        return frozenset({"webauthn"} if self.requires_passkey else {"webauthn", "totp"})

    def set_mfa_enrolled(self, enrolled: bool, now: datetime) -> None:
        """Record whether the account holds an authenticator that satisfies its MFA requirement."""
        self.must_enroll_mfa = not enrolled
        self.mfa_enrolled_at = now if enrolled else None
        self.save(update_fields=["must_enroll_mfa", "mfa_enrolled_at", "updated_at"])

    def access_refusal(self) -> str | None:
        """Why this account may not use any session right now, or None. Fails closed after an unproven restore."""
        if not self.is_active or self.deactivated_at is not None:
            return "account_inactive"
        if self.recovery_pending:
            return "account_recovery_pending"
        return None

    def clean(self) -> None:
        super().clean()
        self.email = normalize_email_address(self.email)

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.email = normalize_email_address(self.email)
        super().save(*args, **kwargs)


class UserSession(models.Model):
    """Server-side record of one browser session; the session key itself is only stored hashed."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(AppUser, on_delete=models.PROTECT, related_name="user_sessions")
    session_key_hash = models.CharField(max_length=64, unique=True)
    authorization_revision = models.PositiveIntegerField()
    is_privileged = models.BooleanField(default=False)
    ip_hash = models.CharField(max_length=64, blank=True)
    user_agent = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    last_seen_at = models.DateTimeField(default=timezone.now)
    absolute_expires_at = models.DateTimeField()
    mfa_verified_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_reason = models.CharField(max_length=64, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(absolute_expires_at__gt=F("created_at")), name="identity_session_expiry_after_creation"
            ),
        ]
        indexes = [models.Index(fields=["user", "revoked_at"], name="identity_session_user_idx")]

    def __str__(self) -> str:
        return f"Session {self.id} for {self.user_id}"

    @staticmethod
    def limits_for(privileged: bool) -> SessionLimits:
        return PRIVILEGED_SESSION_LIMITS if privileged else STANDARD_SESSION_LIMITS

    @classmethod
    def open_for(
        cls,
        user: AppUser,
        *,
        session_key_hash: str,
        privileged: bool,
        started_at: datetime,
        now: datetime,
        ip_hash: str = "",
        user_agent: str = "",
    ) -> UserSession:
        """Record a new session on the user's current revision, capped by the tier's absolute limit."""
        return cls.objects.create(
            user=user,
            session_key_hash=session_key_hash,
            authorization_revision=user.authorization_revision,
            is_privileged=privileged,
            ip_hash=ip_hash,
            user_agent=user_agent[:255],
            created_at=now,
            last_seen_at=now,
            absolute_expires_at=started_at + cls.limits_for(privileged).absolute,
        )

    def rebind(self, session_key_hash: str) -> None:
        """Follow the session to its new key after the key rotates; step-up must be proven again."""
        self.session_key_hash = session_key_hash
        self.mfa_verified_at = None
        self.save(update_fields=["session_key_hash", "mfa_verified_at"])

    def expiry_reason(self, user: AppUser, now: datetime) -> str | None:
        if self.authorization_revision != user.authorization_revision:
            return "authorization_changed"
        if now >= self.absolute_expires_at:
            return "absolute_timeout"
        if now - self.last_seen_at > self.limits_for(self.is_privileged).idle:
            return "idle_timeout"
        return None

    def revoke(self, reason: str, now: datetime) -> None:
        if self.revoked_at is not None:
            return
        self.revoked_at = now
        self.revoked_reason = reason
        self.save(update_fields=["revoked_at", "revoked_reason"])

    def enforce(self, user: AppUser, now: datetime) -> str | None:
        """Check this session for ``user``; revoke it and return the refusal code if it may not continue."""
        if self.user_id != user.pk:
            return "session_invalid"
        if self.revoked_at is not None:
            return "session_revoked"
        reason = self.expiry_reason(user, now)
        if reason is not None:
            self.revoke(reason, now)
            return "authorization_changed" if reason == "authorization_changed" else "session_expired"
        if now - self.last_seen_at >= LAST_SEEN_WRITE_INTERVAL:
            self.last_seen_at = now
            self.save(update_fields=["last_seen_at"])
        return None


class ScopeNode(models.Model):
    """A registered event, school, retreat day or retreat session that grants can point at by id.
    A retreat day or session belongs to exactly one event, fixed when it is registered."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    kind = models.CharField(max_length=32, choices=SCOPE_CHOICES)
    name = models.CharField(max_length=128)
    parent = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="children")
    # EVENT when there is a parent, NULL when not: the composite key on (parent_id, parent_kind) then checks
    # the parent's kind and skips top-level scopes.
    parent_kind = models.CharField(max_length=32, choices=SCOPE_CHOICES, null=True, blank=True)  # noqa: DJ001
    created_by = models.ForeignKey(
        AppUser, on_delete=models.PROTECT, null=True, blank=True, related_name="scopes_registered"
    )
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=~Q(kind=ScopeType.ORGANIZATION.value), name="identity_scope_not_organization"
            ),
            models.CheckConstraint(
                condition=(Q(kind__in=_RETREAT_SCOPE_VALUES) & Q(parent__isnull=False))
                | (~Q(kind__in=_RETREAT_SCOPE_VALUES) & Q(parent__isnull=True)),
                name="identity_scope_parent_only_on_retreats",
            ),
            models.CheckConstraint(
                condition=Q(parent__isnull=True, parent_kind__isnull=True)
                | Q(parent__isnull=False, parent_kind__isnull=False, parent_kind=ScopeType.EVENT.value),
                name="identity_scope_parent_is_event",
            ),
            models.CheckConstraint(
                condition=Q(kind__in=sorted(scope.value for scope in ScopeType)), name="identity_scope_known_kind"
            ),
            models.CheckConstraint(
                condition=~Q(name="") & Q(name=Trim("name")), name="identity_scope_name_present_and_trimmed"
            ),
            models.UniqueConstraint(fields=["id", "kind"], name="identity_scope_id_kind"),
            models.UniqueConstraint(
                "kind",
                Coalesce("parent", Value(NIL_UUID, output_field=models.UUIDField())),
                Lower("name"),
                name="identity_scope_unique_name",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.kind}:{self.name}"

    @classmethod
    def register(
        cls, kind: ScopeType, name: str, *, parent: ScopeNode | None, created_by: AppUser | None, now: datetime
    ) -> ScopeNode:
        if kind == ScopeType.ORGANIZATION:
            raise ValidationError("The organization is not registered as a scope.")
        if (kind in RETREAT_SCOPES) != (parent is not None):
            raise ValidationError("A retreat day or session needs a parent event; nothing else has a parent.")
        if parent is not None and parent.kind != ScopeType.EVENT.value:
            raise ValidationError("A retreat's parent must be an event.")
        return cls.objects.create(
            kind=kind.value,
            name=name,
            parent=parent,
            parent_kind=parent.kind if parent is not None else None,
            created_by=created_by,
            created_at=now,
        )


class Invitation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(max_length=254)
    token_digest = models.CharField(max_length=64, unique=True)
    intended_role = models.CharField(max_length=64, choices=ROLE_CHOICES)
    scope_type = models.CharField(max_length=32, choices=SCOPE_CHOICES)
    scope_id = models.UUIDField(null=True, blank=True)
    scope_ref = models.CharField(max_length=128, blank=True)
    include_descendants = models.BooleanField(default=False)
    sensitivity_tier = models.CharField(max_length=16, choices=TIER_CHOICES, default=SensitivityTier.STANDARD.value)
    # Null only for the bootstrap administrator's invitation.
    invited_by = models.ForeignKey(
        AppUser, on_delete=models.PROTECT, null=True, blank=True, related_name="invitations_sent"
    )
    approved_by = models.ForeignKey(
        AppUser, on_delete=models.PROTECT, null=True, blank=True, related_name="invitations_approved"
    )
    approval_reason = models.TextField(blank=True)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True, blank=True)
    consumed_user = models.ForeignKey(
        AppUser, on_delete=models.PROTECT, null=True, blank=True, related_name="invitations_consumed"
    )
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(expires_at__gt=F("created_at")), name="identity_invitation_expiry_after_creation"
            ),
            models.CheckConstraint(
                condition=~Q(consumed_at__isnull=False, revoked_at__isnull=False),
                name="identity_invitation_not_consumed_and_revoked",
            ),
            models.CheckConstraint(
                condition=_DESCENDANTS_ONLY_ON_EVENTS, name="identity_invitation_descendants_only_events"
            ),
            models.CheckConstraint(
                condition=_RETREATS_NAME_A_REGISTERED_SCOPE, name="identity_invitation_retreat_scope_registered"
            ),
            models.CheckConstraint(
                condition=_NO_SCOPE_ID_ON_ORGANIZATION, name="identity_invitation_no_scope_id_on_organization"
            ),
            models.CheckConstraint(condition=_KNOWN_SCOPE_TYPE, name="identity_invitation_known_scope_type"),
        ]
        indexes = [
            models.Index(fields=["email"], name="identity_invitation_email_idx"),
            models.Index(fields=["scope_id", "scope_type"], name="identity_invitation_scope_idx"),
        ]

    def __str__(self) -> str:
        return f"Invitation {self.id} ({self.intended_role})"


class RoleGrant(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(AppUser, on_delete=models.PROTECT, related_name="role_grants")
    role = models.CharField(max_length=64, choices=ROLE_CHOICES)
    scope_type = models.CharField(max_length=32, choices=SCOPE_CHOICES)
    scope_id = models.UUIDField(null=True, blank=True)
    scope_ref = models.CharField(max_length=128, blank=True)
    include_descendants = models.BooleanField(default=False)
    sensitivity_tier = models.CharField(max_length=16, choices=TIER_CHOICES, default=SensitivityTier.STANDARD.value)
    has_safeguarding_grant = models.BooleanField(default=False)
    valid_from = models.DateTimeField(default=timezone.now)
    valid_until = models.DateTimeField(null=True, blank=True)
    # Null only for the bootstrap administrator's grant.
    approved_by = models.ForeignKey(
        AppUser, on_delete=models.PROTECT, null=True, blank=True, related_name="role_grants_approved"
    )
    approval_reason = models.TextField(blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.ForeignKey(
        AppUser, on_delete=models.PROTECT, null=True, blank=True, related_name="role_grants_revoked"
    )
    revocation_reason = models.TextField(blank=True)
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(approved_by__isnull=True) | ~Q(approved_by=F("user")),
                name="identity_grant_no_self_approval",
            ),
            models.CheckConstraint(
                condition=Q(valid_until__isnull=True) | Q(valid_until__gt=F("valid_from")),
                name="identity_grant_valid_window",
            ),
            models.CheckConstraint(
                condition=_DESCENDANTS_ONLY_ON_EVENTS, name="identity_grant_descendants_only_events"
            ),
            models.CheckConstraint(
                condition=_RETREATS_NAME_A_REGISTERED_SCOPE, name="identity_grant_retreat_scope_registered"
            ),
            models.CheckConstraint(
                condition=_NO_SCOPE_ID_ON_ORGANIZATION, name="identity_grant_no_scope_id_on_organization"
            ),
            models.CheckConstraint(condition=_KNOWN_SCOPE_TYPE, name="identity_grant_known_scope_type"),
            models.CheckConstraint(
                condition=~Q(
                    scope_type=ScopeType.ORGANIZATION.value,
                    role__in=sorted(role.value for role in ORGANIZATION_SCOPE_FORBIDDEN_ROLES),
                ),
                name="identity_grant_no_org_scope_for_scoped_roles",
            ),
            # One active grant per user, role and scope; a missing scope_id counts as one value.
            models.UniqueConstraint(
                "user",
                "role",
                "scope_type",
                Coalesce("scope_id", Value(NIL_UUID, output_field=models.UUIDField())),
                "scope_ref",
                condition=Q(revoked_at__isnull=True),
                name="identity_grant_unique_active",
            ),
        ]
        indexes = [
            models.Index(fields=["user", "revoked_at"], name="identity_grant_user_idx"),
            models.Index(fields=["scope_id", "scope_type"], name="identity_grant_scope_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.role} @ {self.scope_type}:{self.scope_ref or self.scope_id or '-'}"


class MfaRecoveryRequest(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        COMPLETED = "completed", "Completed"
        EXPIRED = "expired", "Expired"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(AppUser, on_delete=models.PROTECT, related_name="mfa_recovery_requests")
    requested_by = models.ForeignKey(AppUser, on_delete=models.PROTECT, related_name="mfa_recoveries_requested")
    approved_by = models.ForeignKey(
        AppUser, on_delete=models.PROTECT, null=True, blank=True, related_name="mfa_recoveries_approved"
    )
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    reason = models.TextField()
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    expires_at = models.DateTimeField()
    decided_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            # Two people: the approver is neither the requester nor the account being recovered.
            models.CheckConstraint(
                condition=Q(approved_by__isnull=True) | (~Q(approved_by=F("requested_by")) & ~Q(approved_by=F("user"))),
                name="identity_mfa_recovery_separate_approver",
            ),
            models.CheckConstraint(
                condition=~Q(status__in=["approved", "completed"], approved_by__isnull=True),
                name="identity_mfa_recovery_approval_recorded",
            ),
            models.CheckConstraint(
                condition=Q(expires_at__gt=F("created_at")), name="identity_mfa_recovery_expiry_after_creation"
            ),
            models.UniqueConstraint(
                fields=["user"], condition=Q(status="pending"), name="identity_mfa_recovery_one_pending"
            ),
        ]

    def __str__(self) -> str:
        return f"MFA recovery {self.id} ({self.status})"

    def status_at(self, now: datetime) -> str:
        """The status as of ``now``: an undecided or approved request past its expiry counts as expired."""
        if self.status in (self.Status.PENDING, self.Status.APPROVED) and self.expires_at <= now:
            return self.Status.EXPIRED.value
        return self.status


class AccessRequest(models.Model):
    """A person asks for access they were refused, or for a lapsed grant to be renewed. An access
    administrator other than the requester resolves or declines it; any grant is made separately."""

    class Kind(models.TextChoices):
        ACCESS = "access", "Access"
        RENEWAL = "renewal", "Renewal"

    class Status(models.TextChoices):
        SUBMITTED = "submitted", "Submitted"
        RESOLVED = "resolved", "Resolved"
        DECLINED = "declined", "Declined"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    requester = models.ForeignKey(AppUser, on_delete=models.PROTECT, related_name="access_requests")
    kind = models.CharField(max_length=16, choices=Kind.choices)
    reason = models.TextField()
    path = models.CharField(max_length=512)
    refusal = models.CharField(max_length=500, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.SUBMITTED)
    decided_by = models.ForeignKey(
        AppUser, on_delete=models.PROTECT, null=True, blank=True, related_name="access_requests_decided"
    )
    decision_note = models.TextField(blank=True)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(decided_by__isnull=True) | ~Q(decided_by=F("requester")),
                name="identity_access_request_no_self_decision",
            ),
            models.CheckConstraint(
                condition=Q(kind__in=["access", "renewal"]) & Q(status__in=["submitted", "resolved", "declined"]),
                name="identity_access_request_known_values",
            ),
            models.CheckConstraint(
                condition=Q(status="submitted") | ~Q(decision_note=""),
                name="identity_access_request_decision_note",
            ),
            models.CheckConstraint(
                condition=Q(status="submitted", decided_by__isnull=True, decided_at__isnull=True)
                | (~Q(status="submitted") & Q(decided_by__isnull=False, decided_at__isnull=False)),
                name="identity_access_request_decision_recorded",
            ),
            # One open request per person, kind and page; a repeat waits for the first to be decided.
            models.UniqueConstraint(
                fields=["requester", "kind", "path"],
                condition=Q(status="submitted"),
                name="identity_access_request_one_open",
            ),
        ]
        indexes = [models.Index(fields=["status", "created_at"], name="identity_access_request_queue")]

    def __str__(self) -> str:
        return f"Access request {self.id} ({self.status})"

    def decide(self, decider: AppUser, status: AccessRequest.Status, note: str, now: datetime) -> None:
        if decider.pk == self.requester_id:
            raise PermissionDeniedError(
                "You cannot decide your own access request.", details={"policy_id": "pol.no-self-decision"}
            )
        if status == self.Status.SUBMITTED:
            raise ValueError("A decision resolves or declines the request.")
        if self.status != self.Status.SUBMITTED:
            raise ConflictError("This access request has already been decided.")
        self.status = status
        self.decided_by = decider
        self.decision_note = note
        self.decided_at = now
        self.save(update_fields=["status", "decided_by", "decision_note", "decided_at"])

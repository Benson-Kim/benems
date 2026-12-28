from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, ClassVar

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.db import models
from django.db.models import Case, F, Q, Value, When
from django.db.models.functions import Coalesce, Lower, Trim
from django.utils import timezone

from apps.identity.domain.policy import scope_label_key
from apps.identity.domain.roles import (
    EXTENDABLE_SCOPES,
    MAX_TIME_BOXED_DAYS,
    ORGANIZATION_SCOPE_FORBIDDEN_ROLES,
    REGISTERED_ONLY_SCOPES,
    RETREAT_SCOPES,
    ROLE_CHOICES,
    ROLE_SCOPES,
    SCOPE_CHOICES,
    TIER_CHOICES,
    TIER_RANK,
    TIME_BOXED_ROLES,
    DirectoryVisibility,
    Role,
    SafeguardingClearance,
    ScopeType,
    SensitivityTier,
)
from apps.platform.domain.errors import ConflictError, PermissionDeniedError, ValidationError
from apps.platform.domain.text import fold_label
from apps.platform.models import NIL_UUID
from apps.platform.services.live_signals import Signal, announce

NOT_SCHEDULED = datetime(1970, 1, 1, tzinfo=UTC)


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
    "SafeguardingAppointmentApproval",
    "ScopeNode",
    "ScopeType",
    "SensitivityTier",
    "UserSession",
]

_EXTENDABLE_SCOPE_VALUES = sorted(scope.value for scope in EXTENDABLE_SCOPES)
_DESCENDANTS_ALLOWED = Q(include_descendants=False) | Q(scope_type__in=_EXTENDABLE_SCOPE_VALUES)
_RETREAT_SCOPE_VALUES = sorted(scope.value for scope in RETREAT_SCOPES)
# Where the database supports it, (scope_id, scope_type) is also a key into ScopeNode (id, kind); see migration 0004.
_NAMES_A_REGISTERED_SCOPE = ~Q(scope_type__in=sorted(scope.value for scope in REGISTERED_ONLY_SCOPES)) | Q(
    scope_id__isnull=False
)


def _in_its_own_scope(role_field: str) -> Q:
    """A role that belongs to one kind of scope is held nowhere else."""
    condition = Q()
    for role, scope in ROLE_SCOPES.items():
        condition &= ~Q(**{role_field: role.value}) | Q(scope_type=scope.value)
    return condition


_TIME_BOXED_ROLE_VALUES = sorted(role.value for role in TIME_BOXED_ROLES)
MAX_TIME_BOXED = timedelta(days=MAX_TIME_BOXED_DAYS)
_NO_SCOPE_ID_ON_ORGANIZATION = ~Q(scope_type=ScopeType.ORGANIZATION.value) | Q(scope_id__isnull=True)
_KNOWN_SCOPE_TYPE = Q(scope_type__in=sorted(scope.value for scope in ScopeType))
_NAMES_ITS_SCOPE = Q(scope_type=ScopeType.ORGANIZATION.value) | Q(scope_id__isnull=False) | ~Q(scope_key="")
# Folding a 128-character name can lengthen it, by up to three characters for one.
SCOPE_KEY_LENGTH = 512


def _with_key(update_fields: Iterable[str] | None, sources: frozenset[str], key: str) -> list[str] | None:
    """``update_fields`` with the derived ``key`` column added when one of its ``sources`` is written."""
    if update_fields is None:
        return None
    fields = set(update_fields)
    return sorted(fields | {key} if fields & sources else fields)


class LabelledScope(models.Model):
    """A row that names a scope by id or by label. ``scope_key`` follows every save(); a queryset update()
    that changes a label-only row must set it too."""

    scope_type = models.CharField(max_length=32, choices=SCOPE_CHOICES)
    scope_id = models.UUIDField(null=True, blank=True)
    scope_ref = models.CharField(max_length=128, blank=True)
    scope_key = models.CharField(max_length=SCOPE_KEY_LENGTH, blank=True, default="", editable=False)

    class Meta:
        abstract = True

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.scope_key = scope_label_key(self.scope_type, self.scope_id, self.scope_ref)
        kwargs["update_fields"] = _with_key(
            kwargs.get("update_fields"), frozenset({"scope_type", "scope_id", "scope_ref"}), "scope_key"
        )
        super().save(*args, **kwargs)

    def point_at(self, node: ScopeNode) -> None:
        self.scope_id = node.pk
        self.scope_ref = node.name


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
    # Someone without a staff role is treated as restricted whatever is stored; see services.directory.
    directory_visibility = models.CharField(
        max_length=16,
        choices=[(item.value, item.value) for item in DirectoryVisibility],
        default=DirectoryVisibility.STANDARD.value,
    )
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
            models.CheckConstraint(
                condition=Q(directory_visibility__in=[item.value for item in DirectoryVisibility]),
                name="identity_appuser_known_visibility",
            ),
        ]

    def __str__(self) -> str:
        return self.email

    def bump_authorization_revision(self) -> None:
        """Invalidate every session on the current revision; atomic in SQL so concurrent bumps are not lost."""
        type(self).objects.filter(pk=self.pk).update(authorization_revision=F("authorization_revision") + 1)
        self.refresh_from_db(fields=["authorization_revision"])
        announce(Signal.ACCESS_CHANGED, {"user_id": str(self.pk)})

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
        announce(Signal.ACCESS_CHANGED, {"session_id": str(self.pk)})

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


@dataclass(frozen=True, slots=True)
class LinkedAccess:
    """What registering a scope did to access that named it by label, for the caller's audit event."""

    linked: int = 0
    expired: tuple[str, ...] = ()
    merged: tuple[dict[str, str], ...] = ()

    def as_metadata(self) -> dict[str, object]:
        return {"linked": self.linked, "expired_grants": list(self.expired), "merged_grants": list(self.merged)}


class ScopeNode(models.Model):
    """A registered event, school, committee or other scope that grants can point at by id.

    A retreat day or session belongs to exactly one event, and a working group to one committee. Both are fixed when
    the scope is registered."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    kind = models.CharField(max_length=32, choices=SCOPE_CHOICES)
    name = models.CharField(max_length=128)
    name_key = models.CharField(max_length=SCOPE_KEY_LENGTH, editable=False)
    parent = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="children")
    # The parent's kind, NULL without one: the composite key on (parent_id, parent_kind) then checks it and skips
    # top-level scopes.
    parent_kind = models.CharField(max_length=32, choices=SCOPE_CHOICES, null=True, blank=True)  # noqa: DJ001
    created_by = models.ForeignKey(
        AppUser, on_delete=models.PROTECT, null=True, blank=True, related_name="scopes_registered"
    )
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    # Set on the node a registration returns; not stored.
    linked_access: LinkedAccess = LinkedAccess()

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=~Q(kind=ScopeType.ORGANIZATION.value), name="identity_scope_not_organization"
            ),
            # The last test of each branch would be unknown, and so pass, if the columns before it could be null.
            models.CheckConstraint(
                condition=Q(
                    kind__in=_RETREAT_SCOPE_VALUES,
                    parent__isnull=False,
                    parent_kind__isnull=False,
                    parent_kind=ScopeType.EVENT.value,
                )
                | (
                    Q(
                        kind=ScopeType.COMMITTEE.value,
                        parent__isnull=False,
                        parent_kind__isnull=False,
                        parent_kind=ScopeType.COMMITTEE.value,
                    )
                    & ~Q(parent=F("id"))
                )
                | (~Q(kind__in=_RETREAT_SCOPE_VALUES) & Q(parent__isnull=True, parent_kind__isnull=True)),
                name="identity_scope_parent_rules",
            ),
            models.CheckConstraint(
                condition=Q(kind__in=sorted(scope.value for scope in ScopeType)), name="identity_scope_known_kind"
            ),
            models.CheckConstraint(
                condition=~Q(name="") & Q(name=Trim("name")), name="identity_scope_name_present_and_trimmed"
            ),
            models.CheckConstraint(condition=~Q(name_key=""), name="identity_scope_name_key_present"),
            models.UniqueConstraint(fields=["id", "kind"], name="identity_scope_id_kind"),
            models.UniqueConstraint(
                "kind",
                Coalesce("parent", Value(NIL_UUID, output_field=models.UUIDField())),
                "name_key",
                name="identity_scope_unique_name",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.kind}:{self.name}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.name_key = fold_label(self.name)
        kwargs["update_fields"] = _with_key(kwargs.get("update_fields"), frozenset({"name"}), "name_key")
        super().save(*args, **kwargs)

    @classmethod
    def register(
        cls,
        kind: ScopeType,
        name: str,
        *,
        parent: ScopeNode | None,
        created_by: AppUser | None,
        now: datetime,
        record_id: uuid.UUID | None = None,
    ) -> ScopeNode:
        """``record_id`` is the id of the record the scope stands for, when it takes that record's id."""
        if kind == ScopeType.ORGANIZATION:
            raise ValidationError("The organization is not registered as a scope.")
        if kind in RETREAT_SCOPES and (parent is None or parent.kind != ScopeType.EVENT.value):
            raise ValidationError("A retreat day or session needs a parent event.")
        if kind == ScopeType.COMMITTEE and parent is not None:
            if parent.kind != ScopeType.COMMITTEE.value:
                raise ValidationError("A working group belongs to a committee.")
            if parent.parent_id is not None:
                raise ValidationError("A working group cannot have working groups of its own.")
        if kind not in RETREAT_SCOPES and kind != ScopeType.COMMITTEE and parent is not None:
            raise ValidationError("Only retreats and working groups belong to another scope.")
        return cls.objects.create(
            id=record_id or uuid.uuid4(),
            kind=kind.value,
            name=name,
            parent=parent,
            parent_kind=parent.kind if parent is not None else None,
            created_by=created_by,
            created_at=now,
        )


class Invitation(LabelledScope):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(max_length=254)
    token_digest = models.CharField(max_length=64, unique=True)
    intended_role = models.CharField(max_length=64, choices=ROLE_CHOICES)
    include_descendants = models.BooleanField(default=False)
    sensitivity_tier = models.CharField(max_length=16, choices=TIER_CHOICES, default=SensitivityTier.STANDARD.value)
    # How long the access lasts once the invitation is accepted. Null has no end.
    grant_valid_days = models.PositiveSmallIntegerField(null=True, blank=True)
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
                condition=_DESCENDANTS_ALLOWED, name="identity_invitation_descendants_allowed_scopes"
            ),
            models.CheckConstraint(condition=_NAMES_A_REGISTERED_SCOPE, name="identity_invitation_registered_scopes"),
            models.CheckConstraint(
                condition=Q(grant_valid_days__isnull=True) | Q(grant_valid_days__gte=1),
                name="identity_invitation_valid_days_positive",
            ),
            models.CheckConstraint(
                condition=~Q(intended_role__in=_TIME_BOXED_ROLE_VALUES)
                | Q(grant_valid_days__isnull=False, grant_valid_days__lte=MAX_TIME_BOXED_DAYS),
                name="identity_invitation_external_guest_max_90d",
            ),
            models.CheckConstraint(
                condition=_NO_SCOPE_ID_ON_ORGANIZATION, name="identity_invitation_no_scope_id_on_organization"
            ),
            models.CheckConstraint(condition=_KNOWN_SCOPE_TYPE, name="identity_invitation_known_scope_type"),
            models.CheckConstraint(condition=_NAMES_ITS_SCOPE, name="identity_invitation_names_its_scope"),
            models.CheckConstraint(
                condition=_in_its_own_scope("intended_role"), name="identity_invitation_role_in_its_own_scope"
            ),
        ]
        indexes = [
            models.Index(fields=["email"], name="identity_invitation_email_idx"),
            models.Index(fields=["scope_id", "scope_type"], name="identity_invitation_scope_idx"),
        ]

    def __str__(self) -> str:
        return f"Invitation {self.id} ({self.intended_role})"


class RoleGrant(LabelledScope):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(AppUser, on_delete=models.PROTECT, related_name="role_grants")
    role = models.CharField(max_length=64, choices=ROLE_CHOICES)
    include_descendants = models.BooleanField(default=False)
    sensitivity_tier = models.CharField(max_length=16, choices=TIER_CHOICES, default=SensitivityTier.STANDARD.value)
    has_safeguarding_grant = models.BooleanField(default=False)
    # Opens only the records a pin names, never the scope as a whole.
    is_resource_pinned = models.BooleanField(default=False)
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
            models.CheckConstraint(condition=_DESCENDANTS_ALLOWED, name="identity_grant_descendants_allowed_scopes"),
            models.CheckConstraint(condition=_NAMES_A_REGISTERED_SCOPE, name="identity_grant_registered_scopes"),
            models.CheckConstraint(
                condition=~Q(role__in=_TIME_BOXED_ROLE_VALUES)
                | Q(
                    valid_until__isnull=False,
                    valid_until__gt=F("valid_from"),
                    valid_until__lte=F("valid_from") + MAX_TIME_BOXED,
                ),
                name="identity_grant_external_guest_max_90d",
            ),
            models.CheckConstraint(
                condition=~Q(role=Role.EXTERNAL_GUEST.value) | Q(is_resource_pinned=True),
                name="identity_grant_external_guest_pinned",
            ),
            # Lets a record about a grant repeat whose it is and where, checked by one composite key.
            models.UniqueConstraint(
                fields=["id", "user", "scope_id", "scope_type"], name="identity_grant_id_holder_scope_unique"
            ),
            models.CheckConstraint(
                condition=_NO_SCOPE_ID_ON_ORGANIZATION, name="identity_grant_no_scope_id_on_organization"
            ),
            models.CheckConstraint(condition=_KNOWN_SCOPE_TYPE, name="identity_grant_known_scope_type"),
            models.CheckConstraint(condition=_NAMES_ITS_SCOPE, name="identity_grant_names_its_scope"),
            models.CheckConstraint(condition=_in_its_own_scope("role"), name="identity_grant_role_in_its_own_scope"),
            models.CheckConstraint(
                condition=~Q(
                    scope_type=ScopeType.ORGANIZATION.value,
                    role__in=sorted(role.value for role in ORGANIZATION_SCOPE_FORBIDDEN_ROLES),
                ),
                name="identity_grant_no_org_scope_for_scoped_roles",
            ),
            # One active grant per user, role and scope, however its label is spelled. A grant scheduled ahead,
            # such as a renewal, may wait beside it: only for those does the starting time tell rows apart.
            models.UniqueConstraint(
                "user",
                "role",
                "scope_type",
                Coalesce("scope_id", Value(NIL_UUID, output_field=models.UUIDField())),
                "scope_key",
                Case(When(valid_from__gt=F("created_at"), then=F("valid_from")), default=Value(NOT_SCHEDULED)),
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

    def absorb(self, duplicates: Iterable[RoleGrant]) -> None:
        """Take on everything the ``duplicates`` of this grant allow, so closing them removes no access.

        Safeguarding clearance cannot be added to a grant, so a cleared duplicate must be the one that is kept."""
        for other in duplicates:
            if other.has_safeguarding_grant and not self.has_safeguarding_grant:
                raise ValueError("Keep the grant that has safeguarding clearance.")
            self.include_descendants = self.include_descendants or other.include_descendants
            self.sensitivity_tier = max(
                self.sensitivity_tier, other.sensitivity_tier, key=lambda tier: TIER_RANK[SensitivityTier(tier)]
            )
            if self.valid_until is not None:
                self.valid_until = max(self.valid_until, other.valid_until) if other.valid_until else None

    def close(self, reason: str, now: datetime, *, by: AppUser | None = None) -> None:
        self.revoked_at = now
        self.revoked_by = by
        self.revocation_reason = reason
        self.save(update_fields=["revoked_at", "revoked_by", "revocation_reason"])


class SafeguardingAppointmentApproval(models.Model):
    """Two custodians agree that a third person may work on safeguarding in one scope. It gives no access by itself:
    one of the two then assigns the role, which uses the approval up."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        CONSUMED = "consumed", "Consumed"
        EXPIRED = "expired", "Expired"
        REJECTED = "rejected", "Rejected"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    target_user = models.ForeignKey(AppUser, on_delete=models.PROTECT, related_name="safeguarding_appointments")
    scope_type = models.CharField(max_length=32, choices=SCOPE_CHOICES)
    scope_id = models.UUIDField(null=True, blank=True)
    clearance_code = models.CharField(
        max_length=32, choices=[(item.value, item.value) for item in SafeguardingClearance]
    )
    vetting_reference = models.CharField(max_length=128)
    reason = models.TextField()
    decision_note = models.TextField(blank=True)
    proposed_by = models.ForeignKey(AppUser, on_delete=models.PROTECT, related_name="+")
    approved_by = models.ForeignKey(AppUser, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    expires_at = models.DateTimeField()
    decided_at = models.DateTimeField(null=True, blank=True)
    consumed_grant = models.OneToOneField(
        RoleGrant, on_delete=models.PROTECT, null=True, blank=True, related_name="safeguarding_appointment"
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=~Q(proposed_by=F("target_user"))
                & (Q(approved_by__isnull=True) | (~Q(approved_by=F("target_user")) & ~Q(approved_by=F("proposed_by")))),
                name="identity_safeguarding_three_people",
            ),
            models.CheckConstraint(
                condition=Q(status="pending", approved_by__isnull=True, decided_at__isnull=True)
                | Q(status="expired")
                | Q(
                    status__in=["approved", "consumed", "rejected"], approved_by__isnull=False, decided_at__isnull=False
                ),
                name="identity_safeguarding_decision_recorded",
            ),
            models.CheckConstraint(
                condition=Q(status="consumed", consumed_grant__isnull=False)
                | (~Q(status="consumed") & Q(consumed_grant__isnull=True)),
                name="identity_safeguarding_used_once",
            ),
            models.CheckConstraint(
                condition=Q(clearance_code__in=[item.value for item in SafeguardingClearance]),
                name="identity_safeguarding_known_clearance",
            ),
            models.CheckConstraint(
                condition=~Q(vetting_reference="") & ~Q(reason=""), name="identity_safeguarding_explained"
            ),
            models.CheckConstraint(
                condition=Q(expires_at__gt=F("created_at")), name="identity_safeguarding_expiry_after_creation"
            ),
            models.CheckConstraint(
                condition=Q(scope_type=ScopeType.ORGANIZATION.value, scope_id__isnull=True)
                | (~Q(scope_type=ScopeType.ORGANIZATION.value) & Q(scope_id__isnull=False)),
                name="identity_safeguarding_names_its_scope",
            ),
            models.UniqueConstraint(
                "target_user",
                "scope_type",
                Coalesce("scope_id", Value(NIL_UUID, output_field=models.UUIDField())),
                condition=Q(status__in=["pending", "approved"]),
                name="identity_safeguarding_one_open",
            ),
        ]
        indexes = [models.Index(fields=["status", "-created_at"], name="identity_safeguarding_queue")]

    def __str__(self) -> str:
        return f"Safeguarding appointment {self.id} ({self.status})"

    def status_at(self, now: datetime) -> str:
        """The status as of ``now``: one still open past its expiry counts as expired."""
        if self.status in (self.Status.PENDING, self.Status.APPROVED) and self.expires_at <= now:
            return self.Status.EXPIRED.value
        return self.status

    def decide(
        self, decider: AppUser, status: SafeguardingAppointmentApproval.Status, note: str, now: datetime
    ) -> None:
        if decider.pk in (self.target_user_id, self.proposed_by_id):
            raise PermissionDeniedError(
                "A different person must decide this.", details={"policy_id": "pol.no-self-decision"}
            )
        current = self.status_at(now)
        if current != self.Status.PENDING:
            raise ConflictError(f"This appointment is {current}.")
        self.status = status
        self.approved_by = decider
        self.decision_note = note
        self.decided_at = now
        self.save(update_fields=["status", "approved_by", "decision_note", "decided_at"])

    def consume(self, grant: RoleGrant) -> None:
        self.status = self.Status.CONSUMED
        self.consumed_grant = grant
        self.save(update_fields=["status", "consumed_grant"])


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

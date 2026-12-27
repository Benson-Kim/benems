from __future__ import annotations

import uuid
from datetime import datetime

from allauth.account.models import EmailAddress
from allauth.mfa.models import Authenticator
from django.contrib.auth.hashers import make_password
from django.db.models import Q
from django.utils import timezone

from apps.identity.models import (
    AccessRequest,
    AppUser,
    Invitation,
    MfaRecoveryRequest,
    RoleGrant,
    SafeguardingAppointmentApproval,
    UserSession,
)
from apps.platform.services.personal_data import ERASED_TEXT, PersonalData, Subject, erased_if_set, registry
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

USER = "user"
_CODES = "Holds codes and identifiers only"
_LABELS = "Names a role, permission or place, or gives a beneficiary's code, never a person's name"


def load_user(user_id: uuid.UUID) -> Subject | None:
    with rls_transaction(SYSTEM_CONTEXT):
        user = AppUser.objects.filter(pk=user_id).first()
        if user is None:
            return None
        grants = RoleGrant.objects.filter(user=user).values_list("pk", flat=True)
        invitations = Invitation.objects.filter(Q(consumed_user=user) | Q(email=user.email))
        records = frozenset([*grants, *invitations.values_list("pk", flat=True)])
    # A short member number could match unrelated text.
    named = {user.email, *([user.member_id] if len(user.member_id) >= 6 else [])}
    return Subject(USER, user.pk, frozenset(named), records=records)


def invited_addresses(records: frozenset[uuid.UUID]) -> frozenset[str]:
    with rls_transaction(SYSTEM_CONTEXT):
        return frozenset(Invitation.objects.filter(pk__in=records).values_list("email", flat=True))


def erased_email(user: AppUser) -> str:
    return f"erased-{user.pk.hex}@erased.invalid"


def _erased_invitation_email(invitation: Invitation) -> str:
    return f"erased-{invitation.pk.hex}@erased.invalid"


def _revoked_unless_used(invitation: Invitation) -> datetime | None:
    """Its link would otherwise still open an account."""
    return invitation.revoked_at or (None if invitation.consumed_at else timezone.now())


registry.subject_kind(USER, load_user, invited_addresses)
registry.declare(
    PersonalData(
        "identity.AppUser",
        rows={USER: lambda subject: AppUser.objects.filter(pk=subject.subject_id)},
        erase={
            "email": erased_email,
            "display_name": "",
            "member_id": "",
            "password": lambda user: make_password(None),
            "is_active": False,
            "deactivated_at": lambda user: user.deactivated_at or timezone.now(),
        },
    ),
    PersonalData(
        "identity.UserSession",
        rows={USER: lambda subject: UserSession.objects.filter(user_id=subject.subject_id)},
        erase={"ip_hash": "", "user_agent": ""},
        keep={"session_key_hash": "A one-way digest", "revoked_reason": _CODES},
    ),
    PersonalData("identity.ScopeNode", keep={"name": _LABELS, "name_key": _LABELS}),
    PersonalData(
        "identity.Invitation",
        rows={
            USER: lambda subject: Invitation.objects.filter(
                Q(consumed_user_id=subject.subject_id) | Q(email__in=subject.identifiers) | Q(pk__in=subject.records)
            )
        },
        erase={
            "email": _erased_invitation_email,
            "approval_reason": ERASED_TEXT,
            "revoked_at": _revoked_unless_used,
        },
        keep={"token_digest": "A one-way digest", "scope_ref": _LABELS, "scope_key": _LABELS},
    ),
    PersonalData(
        "identity.RoleGrant",
        rows={USER: lambda subject: RoleGrant.objects.filter(user_id=subject.subject_id)},
        erase={
            "approval_reason": erased_if_set("approval_reason"),
            "revocation_reason": erased_if_set("revocation_reason"),
        },
        keep={"scope_ref": _LABELS, "scope_key": _LABELS},
    ),
    PersonalData(
        "identity.SafeguardingAppointmentApproval",
        rows={USER: lambda subject: SafeguardingAppointmentApproval.objects.filter(target_user_id=subject.subject_id)},
        erase={
            "vetting_reference": ERASED_TEXT,
            "reason": ERASED_TEXT,
            "decision_note": erased_if_set("decision_note"),
        },
    ),
    PersonalData(
        "identity.MfaRecoveryRequest",
        rows={USER: lambda subject: MfaRecoveryRequest.objects.filter(user_id=subject.subject_id)},
        erase={"reason": ERASED_TEXT},
    ),
    PersonalData(
        "identity.AccessRequest",
        rows={USER: lambda subject: AccessRequest.objects.filter(requester_id=subject.subject_id)},
        erase={
            "reason": ERASED_TEXT,
            "refusal": erased_if_set("refusal"),
            "decision_note": erased_if_set("decision_note"),
        },
        keep={"path": "A page address; the web app puts ids in it, never names"},
    ),
    PersonalData(
        "account.EmailAddress",
        rows={USER: lambda subject: EmailAddress.objects.filter(user_id=subject.subject_id)},
        delete_rows=True,
    ),
    PersonalData("account.EmailConfirmation", keep={"key": "Deleted together with its email address"}),
    PersonalData(
        "mfa.Authenticator",
        rows={USER: lambda subject: Authenticator.objects.filter(user_id=subject.subject_id)},
        delete_rows=True,
    ),
    PersonalData("auth.Permission", keep={"name": _LABELS, "codename": _LABELS}),
    PersonalData("auth.Group", keep={"name": _LABELS}),
    PersonalData("contenttypes.ContentType", keep={"app_label": _CODES, "model": _CODES}),
    PersonalData("sites.Site", keep={"domain": _LABELS, "name": _LABELS}),
    PersonalData(
        "sessions.Session",
        keep={
            "session_key": "Dead once the account closes; the row is purged within a day",
            "session_data": "Dead once the account closes; the row is purged within a day",
        },
    ),
)

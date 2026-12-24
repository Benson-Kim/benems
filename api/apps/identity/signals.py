"""Reactions to sign-in, sign-out, password and authenticator changes: the server's own session records and
the account's MFA enrolment state follow them."""

from __future__ import annotations

import uuid
from typing import Any

from allauth.account.internal.flows.login import clear_authentication_records
from allauth.account.signals import password_changed, password_reset, password_set
from allauth.mfa.models import Authenticator
from allauth.mfa.signals import authenticator_added, authenticator_removed
from django.contrib.auth.signals import user_logged_in, user_logged_out
from django.dispatch import receiver
from django.http import HttpRequest
from django.utils import timezone

from apps.identity.models import AppUser
from apps.identity.services.locking import lock_accounts
from apps.identity.services.mfa import refresh_enrolment
from apps.identity.services.restore import authenticator_reference, record_tombstone
from apps.identity.services.sessions import (
    SESSION_RECORD_KEY,
    SESSION_REFUSAL_ATTR,
    end_sessions,
    register_session,
    session_key_is_taken,
)
from apps.platform.models import RestoreTombstone
from apps.platform.services.audit import record_audit_event
from apps.platform.services.ratelimit import extract_client_ip, hash_ip
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

_RECORDED_ATTR = "_recorded_authenticators"


def _bound_record(request: HttpRequest | None) -> uuid.UUID | None:
    session = getattr(request, "session", None)
    value = session.get(SESSION_RECORD_KEY) if session is not None else None
    try:
        return uuid.UUID(value) if isinstance(value, str) else None
    except ValueError:
        return None


@receiver(user_logged_in, dispatch_uid="identity.register_session")
def on_user_logged_in(sender: object, request: HttpRequest | None, user: object, **kwargs: Any) -> None:
    if request is None or not isinstance(user, AppUser):
        return
    session = request.session
    with rls_transaction(SYSTEM_CONTEXT):
        if not session.session_key:
            session.save()
        if session_key_is_taken(str(session.session_key)):
            session.cycle_key()
        record = register_session(
            user,
            str(session.session_key),
            now=timezone.now(),
            replaces=session.get(SESSION_RECORD_KEY),
            ip_hash=hash_ip(extract_client_ip(request)),
            user_agent=request.headers.get("user-agent", ""),
        )
    session[SESSION_RECORD_KEY] = str(record.pk)


def _end_and_audit(user: AppUser, reason: str, action: str, **which: uuid.UUID | None) -> None:
    with rls_transaction(SYSTEM_CONTEXT):
        ended = end_sessions(user, reason, now=timezone.now(), **which)
        record_audit_event(
            action=action,
            resource_type="user",
            resource_id=str(user.pk),
            outcome="success",
            actor_id=user.pk,
            actor_role="self",
            metadata={"sessions_revoked": ended},
        )


@receiver(user_logged_out, dispatch_uid="identity.end_session")
def on_user_logged_out(sender: object, request: HttpRequest | None, user: object, **kwargs: Any) -> None:
    bound = _bound_record(request)
    if bound is None or not isinstance(user, AppUser):
        return
    refusal = getattr(request, SESSION_REFUSAL_ATTR, "")
    if refusal:
        # The server ended this session. The audit log must not say that the person signed out.
        with rls_transaction(SYSTEM_CONTEXT):
            end_sessions(user, refusal, now=timezone.now(), only=bound)
        return
    _end_and_audit(user, "signed_out", "auth.logout", only=bound)


@receiver(password_changed, dispatch_uid="identity.password_changed")
@receiver(password_set, dispatch_uid="identity.password_set")
def on_password_changed(sender: object, request: HttpRequest | None, user: object, **kwargs: Any) -> None:
    if isinstance(user, AppUser):
        if request is not None:
            clear_authentication_records(request)
        _end_and_audit(user, "password_changed", "auth.password_change", keep=_bound_record(request))


@receiver(password_reset, dispatch_uid="identity.password_reset")
def on_password_reset(sender: object, user: object, **kwargs: Any) -> None:
    if isinstance(user, AppUser):
        _end_and_audit(user, "password_reset", "auth.password_reset")


def _record_enrolment(request: HttpRequest | None, user: object, authenticator: Authenticator, action: str) -> None:
    if not isinstance(user, AppUser):
        return
    now = timezone.now()
    with rls_transaction(SYSTEM_CONTEXT):
        account = lock_accounts(user.pk)[user.pk]
        had_to_enrol = account.must_enroll_mfa
        enrolled = refresh_enrolment(account, now)
        user.must_enroll_mfa, user.mfa_enrolled_at = account.must_enroll_mfa, account.mfa_enrolled_at
        ended = 0
        if had_to_enrol and enrolled:
            # Sessions opened with the password alone must not gain access now that enrolment is complete.
            ended = end_sessions(account, "mfa_enrolled", now=now, keep=_bound_record(request))
        record_audit_event(
            action=action,
            resource_type="user",
            resource_id=str(user.pk),
            outcome="success",
            actor_id=user.pk,
            actor_role="self",
            metadata={"authenticator_type": authenticator.type, "enrolled": enrolled, "sessions_revoked": ended},
        )


def record_authenticator_added(request: HttpRequest, user: object, authenticator: Authenticator) -> None:
    """Once per request and authenticator, however often it is announced."""
    recorded: set[int] = getattr(request, _RECORDED_ATTR, set())
    if authenticator.pk not in recorded:
        _record_enrolment(request, user, authenticator, "mfa.authenticator_added")
        setattr(request, _RECORDED_ATTR, recorded | {authenticator.pk})


@receiver(authenticator_added, dispatch_uid="identity.authenticator_added")
def on_authenticator_added(
    sender: object, user: object, authenticator: Authenticator, request: HttpRequest | None = None, **kwargs: Any
) -> None:
    if request is not None:
        record_authenticator_added(request, user, authenticator)
    else:
        _record_enrolment(None, user, authenticator, "mfa.authenticator_added")


@receiver(authenticator_removed, dispatch_uid="identity.authenticator_removed")
def on_authenticator_removed(
    sender: object, user: object, authenticator: Authenticator, request: HttpRequest | None = None, **kwargs: Any
) -> None:
    record_tombstone(
        RestoreTombstone.ControlType.AUTHENTICATOR_REMOVED,
        authenticator_reference(authenticator),
        "Removed by its holder",
        now=timezone.now(),
        target_kind=authenticator.type,
    )
    _record_enrolment(request, user, authenticator, "mfa.authenticator_removed")

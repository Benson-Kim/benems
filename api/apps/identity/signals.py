"""Reactions to sign-in and authenticator changes: session registration and MFA enrolment state."""

from __future__ import annotations

from typing import Any

from allauth.mfa.models import Authenticator
from allauth.mfa.signals import authenticator_added, authenticator_removed
from django.contrib.auth.signals import user_logged_in
from django.dispatch import receiver
from django.http import HttpRequest
from django.utils import timezone

from apps.identity.models import AppUser
from apps.identity.services.sessions import SESSION_RECORD_KEY, register_session
from apps.platform.services.audit import record_audit_event
from apps.platform.services.ratelimit import extract_client_ip, hash_ip
from apps.platform.services.rls import actor_context_for_user, rls_transaction


def satisfies_mfa_requirement(user: AppUser) -> bool:
    return Authenticator.objects.filter(user=user, type__in=user.mfa_authenticator_types()).exists()


@receiver(user_logged_in, dispatch_uid="identity.register_session")
def on_user_logged_in(sender: object, request: HttpRequest | None, user: object, **kwargs: Any) -> None:
    if request is None or not isinstance(user, AppUser):
        return
    ctx = actor_context_for_user(user)
    if ctx is None:
        return
    session = request.session
    if not session.session_key:
        session.save()
    session_key = session.session_key
    if not session_key:
        return
    with rls_transaction(ctx):
        record = register_session(
            user,
            session_key,
            now=timezone.now(),
            ip_hash=hash_ip(extract_client_ip(request)),
            user_agent=request.headers.get("user-agent", ""),
        )
    session[SESSION_RECORD_KEY] = str(record.pk)


def _record_enrolment(user: object, authenticator: Authenticator, action: str) -> None:
    if not isinstance(user, AppUser):
        return
    ctx = actor_context_for_user(user)
    if ctx is None:
        return
    with rls_transaction(ctx):
        enrolled = satisfies_mfa_requirement(user)
        if enrolled == user.must_enroll_mfa:
            user.set_mfa_enrolled(enrolled, timezone.now())
        record_audit_event(
            action=action,
            resource_type="user",
            resource_id=str(user.pk),
            outcome="success",
            actor_id=user.pk,
            actor_role="self",
            metadata={"authenticator_type": authenticator.type, "enrolled": enrolled},
        )


@receiver(authenticator_added, dispatch_uid="identity.authenticator_added")
def on_authenticator_added(sender: object, user: object, authenticator: Authenticator, **kwargs: Any) -> None:
    _record_enrolment(user, authenticator, "mfa.authenticator_added")


@receiver(authenticator_removed, dispatch_uid="identity.authenticator_removed")
def on_authenticator_removed(sender: object, user: object, authenticator: Authenticator, **kwargs: Any) -> None:
    _record_enrolment(user, authenticator, "mfa.authenticator_removed")

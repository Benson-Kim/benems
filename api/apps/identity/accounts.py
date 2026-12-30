"""Invitation-only accounts and MFA secrets encrypted at rest."""

from __future__ import annotations

from typing import Any, cast

from allauth.account.adapter import DefaultAccountAdapter
from allauth.account.auth_backends import AuthenticationBackend
from allauth.account.internal.flows.login import clear_authentication_records
from allauth.account.internal.flows.signup import send_unknown_account_mail
from allauth.account.internal.stagekit import clear_login
from allauth.account.models import EmailAddress
from allauth.mfa.adapter import DefaultMFAAdapter
from allauth.mfa.models import Authenticator
from django.conf import settings
from django.contrib.auth.base_user import AbstractBaseUser
from django.contrib.auth.hashers import make_password
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import HttpRequest, HttpResponse

from apps.identity.models import AppUser, normalize_email_address
from apps.identity.services.locking import lock_accounts
from apps.platform.domain.errors import PermissionDeniedError, ValidationError
from apps.platform.services.crypto import KeyRing, seal, unseal
from apps.platform.services.ratelimit import extract_client_ip
from apps.platform.services.rls import SYSTEM_CONTEXT, ActorContext, actor_context_for_user, rls_transaction


class BenemsMFAAdapter(DefaultMFAAdapter):
    """TOTP secrets and recovery-code seeds are sealed with the MFA encryption keys before storage."""

    def encrypt(self, text: str) -> str:
        return seal(text, KeyRing.MFA)

    def decrypt(self, encrypted_text: str) -> str:
        return unseal(encrypted_text, KeyRing.MFA)

    def can_delete_authenticator(self, authenticator: Authenticator) -> bool:
        """The last authenticator that meets the account's MFA requirement stays; a lost device goes
        through dual-control MFA recovery instead."""
        if authenticator.type == Authenticator.Type.RECOVERY_CODES:
            return True
        others = Authenticator.objects.filter(user_id=authenticator.user_id).exclude(pk=authenticator.pk)
        return others.filter(type__in=authenticator.user.mfa_authenticator_types()).exists()


class AccountBackend(AuthenticationBackend):
    """Looks accounts up as the system, because no actor exists until one is found."""

    def authenticate(  # type: ignore[override]
        self, request: HttpRequest | None, **credentials: Any
    ) -> AppUser | None:
        with rls_transaction(SYSTEM_CONTEXT):
            return cast("AppUser | None", super().authenticate(request, **credentials))

    def get_user(self, user_id: Any) -> AppUser | None:
        with rls_transaction(SYSTEM_CONTEXT):
            return super().get_user(user_id)


def _refused_entry(user: AbstractBaseUser) -> bool:
    return isinstance(user, AppUser) and user.access_refusal() is not None


def _user_context(user: AbstractBaseUser) -> ActorContext:
    ctx = actor_context_for_user(user)
    if ctx is None:
        raise PermissionDenied("No authenticated actor for this account change.")
    return ctx


class BenemsAccountAdapter(DefaultAccountAdapter):
    """Accounts exist only through invitations, so public signup is closed."""

    def is_open_for_signup(self, request: HttpRequest) -> bool:
        return False

    def clean_email(self, email: str) -> str:
        return str(super().clean_email(normalize_email_address(email)))

    def get_client_ip(self, request: HttpRequest) -> str:
        """Uses the platform's client-IP rule, which ignores a malformed X-Forwarded-For."""
        ip = extract_client_ip(request)
        if not ip:
            raise PermissionDenied("Unable to determine the client address.")
        return ip

    def consume_dummy_password_hash(self, password: str) -> None:
        """Spend one password hash so an unknown account takes as long to refuse as a wrong password."""
        make_password(password)

    def pre_login(self, request: HttpRequest, user: AbstractBaseUser, **kwargs: Any) -> HttpResponse | None:
        if _refused_entry(user):
            clear_login(request)
            clear_authentication_records(request)
            return self.respond_user_inactive(request, user)
        return super().pre_login(request, user, **kwargs)

    def send_mail(self, template_prefix: str, email: str, context: dict[str, Any]) -> None:
        """Sent once the change it reports is committed, and never while holding database locks."""
        deliver = super().send_mail
        transaction.on_commit(lambda: deliver(template_prefix, email, context), robust=True)

    def send_password_reset_mail(self, user: AbstractBaseUser, email: str, context: dict[str, Any]) -> None:
        """An account that may not sign in is answered like an unknown address, mail and its delay included,
        so the answer never shows that the account exists."""
        if _refused_entry(user):
            send_unknown_account_mail(context["request"], email)
        else:
            valid_minutes = settings.PASSWORD_RESET_TIMEOUT // 60
            super().send_password_reset_mail(user, email, {**context, "valid_minutes": valid_minutes})

    # The account row is writable only by the system or in a transaction that names that account.

    def login(self, request: HttpRequest, user: AbstractBaseUser) -> None:
        with rls_transaction(_user_context(user)):
            stored = lock_accounts(user.pk).get(user.pk)
            if stored is None or _refused_entry(stored):
                clear_login(request)
                raise PermissionDeniedError("This account cannot sign in.")
            super().login(request, user)

    def set_password(self, user: AbstractBaseUser, password: str) -> None:
        if _refused_entry(user):
            raise ValidationError("This password reset link is no longer valid.")
        with rls_transaction(_user_context(user)):
            super().set_password(user, password)

    def confirm_email(self, request: HttpRequest, email_address: EmailAddress) -> bool:
        with rls_transaction(SYSTEM_CONTEXT):
            return bool(super().confirm_email(request, email_address))

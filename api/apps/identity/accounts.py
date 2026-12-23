"""Invitation-only accounts and MFA secrets encrypted at rest."""

from __future__ import annotations

from allauth.account.adapter import DefaultAccountAdapter
from allauth.account.models import EmailAddress
from allauth.mfa.adapter import DefaultMFAAdapter
from allauth.mfa.models import Authenticator
from django.contrib.auth.base_user import AbstractBaseUser
from django.contrib.auth.hashers import make_password
from django.core.exceptions import PermissionDenied
from django.http import HttpRequest

from apps.identity.models import normalize_email_address
from apps.platform.services.crypto import seal, unseal
from apps.platform.services.ratelimit import extract_client_ip
from apps.platform.services.rls import ActorContext, actor_context_for_user, rls_transaction


class BenemsMFAAdapter(DefaultMFAAdapter):
    """TOTP secrets and recovery-code seeds are sealed with the MFA encryption keys before storage."""

    def encrypt(self, text: str) -> str:
        return seal(text)

    def decrypt(self, encrypted_text: str) -> str:
        return unseal(encrypted_text)

    def can_delete_authenticator(self, authenticator: Authenticator) -> bool:
        """The last authenticator that meets the account's MFA requirement stays; a lost device goes
        through dual-control MFA recovery instead."""
        if authenticator.type == Authenticator.Type.RECOVERY_CODES:
            return True
        others = Authenticator.objects.filter(user_id=authenticator.user_id).exclude(pk=authenticator.pk)
        return others.filter(type__in=authenticator.user.mfa_authenticator_types()).exists()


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

    # The account row is writable only in a transaction that names that account, so the writes made
    # by sign-in, password reset and email confirmation run inside one.

    def login(self, request: HttpRequest, user: AbstractBaseUser) -> None:
        with rls_transaction(_user_context(user)):
            super().login(request, user)

    def set_password(self, user: AbstractBaseUser, password: str) -> None:
        with rls_transaction(_user_context(user)):
            super().set_password(user, password)

    def confirm_email(self, request: HttpRequest, email_address: EmailAddress) -> bool:
        with rls_transaction(_user_context(email_address.user)):
            return bool(super().confirm_email(request, email_address))

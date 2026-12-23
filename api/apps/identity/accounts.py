"""django-allauth adapters: invitation-only accounts and MFA secrets encrypted at rest."""

from __future__ import annotations

from functools import lru_cache

from allauth.account.adapter import DefaultAccountAdapter
from allauth.account.models import EmailAddress
from allauth.mfa.adapter import DefaultMFAAdapter
from cryptography.fernet import Fernet, MultiFernet
from django.conf import settings
from django.contrib.auth.base_user import AbstractBaseUser
from django.contrib.auth.hashers import make_password
from django.core.exceptions import ImproperlyConfigured, PermissionDenied
from django.http import HttpRequest

from apps.identity.models import normalize_email_address
from apps.platform.services.ratelimit import extract_client_ip
from apps.platform.services.rls import ActorContext, actor_context_for_user, rls_transaction


@lru_cache(maxsize=4)
def _multi_fernet(keys: tuple[str, ...]) -> MultiFernet:
    return MultiFernet([Fernet(key.encode("ascii")) for key in keys])


def _configured_keys() -> tuple[str, ...]:
    keys = tuple(getattr(settings, "MFA_ENCRYPTION_KEYS", ()) or ())
    if not keys:
        raise ImproperlyConfigured("MFA_ENCRYPTION_KEYS must list at least one Fernet key.")
    return keys


class BenemsMFAAdapter(DefaultMFAAdapter):
    """allauth stores TOTP secrets and recovery-code seeds through encrypt(); the default is a no-op.

    The first key encrypts; every listed key can decrypt, so keys rotate without a flag day. A value
    that no key can decrypt raises cryptography's InvalidToken rather than being used.
    """

    def encrypt(self, text: str) -> str:
        return _multi_fernet(_configured_keys()).encrypt(text.encode("utf-8")).decode("ascii")

    def decrypt(self, encrypted_text: str) -> str:
        return _multi_fernet(_configured_keys()).decrypt(encrypted_text.encode("ascii")).decode("utf-8")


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
        """allauth's own helper raises ImproperlyConfigured (a 500) on a short X-Forwarded-For."""
        ip = extract_client_ip(request)
        if not ip:
            raise PermissionDenied("Unable to determine the client address.")
        return ip

    def consume_dummy_password_hash(self, password: str) -> None:
        """Spend one password hash so an unknown account takes as long to refuse as a wrong password."""
        make_password(password)

    # The account's own row is only writable inside a transaction that names it (identity RLS), so
    # the writes allauth makes for sign-in, password reset and email confirmation are scoped here.

    def login(self, request: HttpRequest, user: AbstractBaseUser) -> None:
        with rls_transaction(_user_context(user)):
            super().login(request, user)

    def set_password(self, user: AbstractBaseUser, password: str) -> None:
        with rls_transaction(_user_context(user)):
            super().set_password(user, password)

    def confirm_email(self, request: HttpRequest, email_address: EmailAddress) -> bool:
        with rls_transaction(_user_context(email_address.user)):
            return bool(super().confirm_email(request, email_address))

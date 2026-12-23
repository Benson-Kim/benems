"""Which authenticators an account holds and whether they meet its MFA requirement."""

from __future__ import annotations

from datetime import datetime

from allauth.mfa.models import Authenticator

from apps.identity.models import AppUser

SECOND_FACTORS = frozenset({Authenticator.Type.TOTP.value, Authenticator.Type.WEBAUTHN.value})


def held_second_factors(user: AppUser) -> frozenset[str]:
    """Recovery codes are left out: they replace a lost factor and are not one themselves."""
    return frozenset(Authenticator.objects.filter(user=user, type__in=SECOND_FACTORS).values_list("type", flat=True))


def satisfies_mfa_requirement(user: AppUser) -> bool:
    return bool(held_second_factors(user) & user.mfa_authenticator_types())


def refresh_enrolment(user: AppUser, now: datetime) -> bool:
    """Bring the account's enrolment state in line with the authenticators it holds; returns the state."""
    enrolled = satisfies_mfa_requirement(user)
    if enrolled == user.must_enroll_mfa:
        user.set_mfa_enrolled(enrolled, now)
    return enrolled


def require_passkey(user: AppUser, now: datetime) -> None:
    """Hold an account with a privileged role to a phishing-resistant authenticator. One that has only an
    authenticator app can still sign in with it, but reaches nothing except passkey enrolment."""
    if user.requires_passkey:
        return
    user.requires_passkey = True
    user.save(update_fields=["requires_passkey", "updated_at"])
    refresh_enrolment(user, now)

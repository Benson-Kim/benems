"""Password reset keys that stop working while their account is closed.

Loaded by the sign-in library through ACCOUNT_PASSWORD_RESET_TOKEN_GENERATOR while its own forms module is
still loading. Importing this module first would find the class below undefined.
"""

from __future__ import annotations

from allauth.account.forms import EmailAwarePasswordResetTokenGenerator

from apps.identity.models import AppUser


class OpenAccountTokenGenerator(EmailAwarePasswordResetTokenGenerator):
    def check_token(self, user: AppUser | None, token: str | None) -> bool:
        """A closed account's key is answered like one that was never issued, so a key holder learns nothing
        about the account from it."""
        valid = bool(super().check_token(user, token))
        return valid and user is not None and user.access_refusal() is None

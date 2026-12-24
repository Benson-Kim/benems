"""Confirming it is you with an authenticator app code, and never with a recovery code.

A recovery code works once and no protected change accepts it as proof, so spending one here would only lose it.
"""

from __future__ import annotations

from allauth.core.internal.cryptokit import compare_user_code
from allauth.headless.mfa.inputs import ReauthenticateInput
from allauth.headless.mfa.views import ReauthenticateView
from allauth.mfa.models import Authenticator
from allauth.mfa.recovery_codes.internal.auth import RecoveryCodes

from apps.identity.models import AppUser

# Matches no code once the library has stripped the punctuation.
_WRONG_CODE = "-"


def _is_recovery_code(user: AppUser, code: str) -> bool:
    codes = Authenticator.objects.filter(user=user, type=Authenticator.Type.RECOVERY_CODES).first()
    if codes is None:
        return False
    return any(compare_user_code(actual=code, expected=unused) for unused in RecoveryCodes(codes).get_unused_codes())


class AppCodeInput(ReauthenticateInput):
    def clean_code(self) -> str:
        """A recovery code goes on as a wrong code. It counts towards the limit on attempts and gets the same
        answer, so nobody can use this route to find out which recovery codes are valid."""
        if _is_recovery_code(self.user, self.cleaned_data["code"]):
            self.cleaned_data["code"] = _WRONG_CODE
        return str(super().clean_code())


class ConfirmWithAppCodeView(ReauthenticateView):
    input_class = AppCodeInput

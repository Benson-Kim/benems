"""Proof that someone approved a statement of this app with one of their own passkeys."""

from __future__ import annotations

from dataclasses import dataclass

from allauth.mfa.webauthn.internal.auth import get_credentials, get_server
from fido2.utils import websafe_encode

from apps.identity.models import AppUser
from apps.platform.domain.errors import ValidationError
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction


@dataclass(frozen=True, slots=True)
class PasskeyStatement:
    credential_id: bytes
    signature: bytes
    authenticator_data: bytes
    client_data: bytes


def verify_statement(user: AppUser, statement: PasskeyStatement, digest: bytes) -> None:
    """The passkey signed ``digest``, on this site, after checking who was holding it."""
    with rls_transaction(SYSTEM_CONTEXT):
        credentials = get_credentials(user)
    response = {
        "id": websafe_encode(statement.credential_id),
        "rawId": websafe_encode(statement.credential_id),
        "type": "public-key",
        "response": {
            "clientDataJSON": websafe_encode(statement.client_data),
            "authenticatorData": websafe_encode(statement.authenticator_data),
            "signature": websafe_encode(statement.signature),
        },
        "clientExtensionResults": {},
    }
    state = {"challenge": websafe_encode(digest), "user_verification": "required"}
    try:
        get_server().authenticate_complete(state, credentials, response)
    except (ValueError, TypeError, KeyError) as error:
        raise ValidationError("The passkey did not approve this device. Try again.") from error

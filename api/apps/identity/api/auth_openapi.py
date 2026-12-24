"""The OpenAPI description of the sign-in and health routes, which no route table describes.

The sign-in library answers with {status, data, meta}; refusals added by this server use ErrorEnvelope.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

Schema = Mapping[str, Any]


def _ref(name: str) -> dict[str, str]:
    return {"$ref": f"#/components/schemas/{name}"}


def _object(required: Mapping[str, Schema], optional: Mapping[str, Schema] | None = None) -> dict[str, Any]:
    properties = {**required, **(optional or {})}
    schema: dict[str, Any] = {"type": "object", "properties": {name: dict(value) for name, value in properties.items()}}
    if required:
        schema["required"] = list(required)
    return schema


def _list(items: Schema) -> dict[str, Any]:
    return {"type": "array", "items": dict(items)}


def _reply(status: int, data: Schema | None = None, meta: Schema | None = None) -> dict[str, Any]:
    parts: dict[str, Schema] = {"status": {"type": "integer", "const": status}}
    if data is not None:
        parts["data"] = data
    if meta is not None:
        parts["meta"] = meta
    return _object(parts)


TEXT: Schema = {"type": "string"}
SECRET_TEXT: Schema = {"type": "string", "writeOnly": True}
BOOLEAN: Schema = {"type": "boolean"}
INTEGER: Schema = {"type": "integer"}
TIMESTAMP: Schema = {"type": "number", "description": "Seconds since the Unix epoch."}
BROWSER_JSON: Schema = {"type": "object", "description": "Passed to or from the browser's WebAuthn API unchanged."}
AUTHENTICATOR_TYPE: Schema = {"type": "string", "enum": ["recovery_codes", "totp", "webauthn"]}
_IS_AUTHENTICATED = _object({"is_authenticated": BOOLEAN})

SCHEMAS: Mapping[str, dict[str, Any]] = {
    "AuthUser": _object({"id": TEXT, "display": TEXT, "has_usable_password": BOOLEAN}, {"email": TEXT}),
    "AuthMethod": _object({"method": TEXT, "at": TIMESTAMP}, {"type": AUTHENTICATOR_TYPE, "reauthenticated": BOOLEAN}),
    "AuthFlow": _object({"id": TEXT}, {"is_pending": BOOLEAN, "types": _list(AUTHENTICATOR_TYPE)}),
    "AuthSignedIn": _reply(
        200, _object({"user": _ref("AuthUser"), "methods": _list(_ref("AuthMethod"))}), _IS_AUTHENTICATED
    ),
    "AuthNextSteps": _reply(
        401,
        _object({"flows": _list(_ref("AuthFlow"))}, {"user": _ref("AuthUser"), "methods": _list(_ref("AuthMethod"))}),
        _IS_AUTHENTICATED,
    ),
    "AuthInputErrors": _object(
        {
            "status": {"type": "integer", "const": 400},
            "errors": _list(_object({"code": TEXT, "message": TEXT}, {"param": TEXT})),
        }
    ),
    # The library's own 409 and 429 carry a status and sometimes errors; this server's carry an envelope.
    "AuthRefused": {
        "anyOf": [
            _ref("ErrorEnvelope"),
            _object({"status": INTEGER}, {"errors": _list(_object({"code": TEXT, "message": TEXT}, {"param": TEXT}))}),
        ]
    },
    "PasswordResetAccount": _reply(200, _object({"user": _ref("AuthUser")})),
    "AuthDone": _object({"status": {"type": "integer", "const": 200}}),
    "AuthConfiguration": _reply(200, {"type": "object"}),
    "Authenticator": _object(
        {
            "type": AUTHENTICATOR_TYPE,
            "created_at": TIMESTAMP,
            "last_used_at": {"anyOf": [TIMESTAMP, {"type": "null"}]},
        },
        {
            "id": INTEGER,
            "name": TEXT,
            "is_passwordless": BOOLEAN,
            "total_code_count": INTEGER,
            "unused_code_count": INTEGER,
            "unused_codes": _list(TEXT),
        },
    ),
    "AuthenticatorReply": _reply(200, _ref("Authenticator")),
    "AuthenticatorListReply": _reply(200, _list(_ref("Authenticator"))),
    "PasskeyCreationOptions": _reply(200, _object({"creation_options": BROWSER_JSON})),
    "PasskeyRequestOptions": _reply(200, _object({"request_options": BROWSER_JSON})),
    "TotpSetup": _reply(404, meta=_object({"secret": TEXT, "totp_url": TEXT})),
    "HealthReply": _object(
        {"status": {"type": "string", "enum": ["ok", "unavailable"]}},
        {"checks": {"type": "object", "additionalProperties": {"type": "string"}}},
    ),
}


@dataclass(frozen=True, slots=True)
class LibraryOperation:
    """``replies`` maps a status to a schema of this module; ``refusals`` are answered with AuthRefused."""

    operation_id: str
    summary: str
    replies: Mapping[int, str]
    body: Schema | None = None
    refusals: tuple[int, ...] = ()
    signed_in: bool = False
    parameters: tuple[Schema, ...] = ()


def _op(
    operation_id: str,
    summary: str,
    success: str,
    *others: tuple[int, str],
    body: Schema | None = None,
    refusals: tuple[int, ...] = (),
    signed_in: bool = False,
    parameters: tuple[Schema, ...] = (),
) -> LibraryOperation:
    replies = {200: success, **dict(others)}
    if body is not None:
        replies.setdefault(400, "AuthInputErrors")
    if signed_in:
        replies.setdefault(401, "AuthNextSteps")
    return LibraryOperation(operation_id, summary, replies, body, refusals, signed_in, parameters)


_NEXT = (401, "AuthNextSteps")
_CODE = _object({"code": SECRET_TEXT})
_CREDENTIAL = _object({"credential": BROWSER_JSON})
_RESET_KEY: Schema = {
    "name": "X-Password-Reset-Key",
    "in": "header",
    "required": True,
    "description": "The key from the reset email.",
    "schema": {"type": "string"},
}

_PASSWORDLESS: Schema = {
    "name": "passwordless",
    "in": "query",
    "required": False,
    "description": "Ask for a passkey that can sign in on its own. Sending it is enough; its value is ignored.",
    "schema": {"type": "string"},
}

AUTH_OPERATIONS: Mapping[str, Mapping[str, LibraryOperation]] = {
    "v1/config": {"GET": _op("getAuthConfiguration", "Sign-in options", "AuthConfiguration")},
    "v1/auth/session": {
        "GET": _op("getAuthSession", "Whether the browser is signed in, and what is left to do", "AuthSignedIn", _NEXT),
        "DELETE": LibraryOperation(
            "signOut", "Sign out; the answer is 401 because nobody is signed in any more", {401: "AuthNextSteps"}
        ),
    },
    "v1/auth/login": {
        "POST": _op(
            "signIn",
            "Sign in with an email address and password",
            "AuthSignedIn",
            _NEXT,
            body=_object({"email": TEXT, "password": SECRET_TEXT}),
            refusals=(409, 429),
        )
    },
    "v1/auth/reauthenticate": {
        "POST": _op(
            "confirmWithPassword",
            "Confirm it is you with a password; only for an account with no authenticator yet",
            "AuthSignedIn",
            body=_object({"password": SECRET_TEXT}),
            refusals=(429,),
            signed_in=True,
        )
    },
    "v1/auth/password/request": {
        "POST": _op(
            "requestPasswordReset",
            "Email a password reset link; the answer never says whether the account exists",
            "AuthDone",
            body=_object({"email": TEXT}),
            refusals=(429,),
        )
    },
    "v1/auth/password/reset": {
        "GET": _op(
            "checkPasswordResetKey",
            "Whether a reset key is still valid",
            "PasswordResetAccount",
            (400, "AuthInputErrors"),
            parameters=(_RESET_KEY,),
        ),
        "POST": LibraryOperation(
            "resetPassword",
            "Set a new password with a reset key; the answer is 401 because the person still has to sign in",
            {400: "AuthInputErrors", 401: "AuthNextSteps"},
            body=_object({"key": SECRET_TEXT, "password": SECRET_TEXT}),
            refusals=(429,),
        ),
    },
    "v1/auth/2fa/authenticate": {
        "POST": _op(
            "finishSignInWithCode",
            "Finish signing in with an authenticator app or recovery code",
            "AuthSignedIn",
            _NEXT,
            body=_CODE,
            refusals=(429,),
        )
    },
    "v1/auth/2fa/reauthenticate": {
        "POST": _op(
            "confirmWithCode",
            "Confirm it is you with an authenticator app code",
            "AuthSignedIn",
            body=_CODE,
            refusals=(429,),
            signed_in=True,
        )
    },
    "v1/auth/webauthn/authenticate": {
        "GET": _op(
            "startSignInWithPasskey", "Options for finishing sign-in with a passkey", "PasskeyRequestOptions", _NEXT
        ),
        "POST": _op(
            "finishSignInWithPasskey",
            "Finish signing in with a passkey",
            "AuthSignedIn",
            _NEXT,
            body=_CREDENTIAL,
        ),
    },
    "v1/auth/webauthn/reauthenticate": {
        "GET": _op(
            "startConfirmWithPasskey", "Options for confirming with a passkey", "PasskeyRequestOptions", signed_in=True
        ),
        "POST": _op(
            "confirmWithPasskey", "Confirm it is you with a passkey", "AuthSignedIn", body=_CREDENTIAL, signed_in=True
        ),
    },
    "v1/auth/webauthn/login": {
        "GET": _op(
            "startPasskeySignIn",
            "Options for signing in with a passkey alone",
            "PasskeyRequestOptions",
            refusals=(429,),
        ),
        "POST": _op(
            "signInWithPasskey",
            "Sign in with a passkey alone",
            "AuthSignedIn",
            _NEXT,
            body=_CREDENTIAL,
            refusals=(409, 429),
        ),
    },
    "v1/account/password/change": {
        "POST": _op(
            "changePassword",
            "Change the password and end the other sessions",
            "AuthSignedIn",
            body=_object({"new_password": SECRET_TEXT}, {"current_password": SECRET_TEXT}),
            refusals=(429,),
            signed_in=True,
        )
    },
    "v1/account/authenticators": {
        "GET": _op("listAuthenticators", "The person's authenticators", "AuthenticatorListReply", signed_in=True)
    },
    "v1/account/authenticators/totp": {
        "GET": _op(
            "getAuthenticatorApp",
            "The authenticator app, or the secret for adding one",
            "AuthenticatorReply",
            (404, "TotpSetup"),
            refusals=(403, 409),
            signed_in=True,
        ),
        "POST": _op(
            "addAuthenticatorApp",
            "Add an authenticator app",
            "AuthenticatorReply",
            body=_CODE,
            refusals=(409,),
            signed_in=True,
        ),
        "DELETE": _op(
            "removeAuthenticatorApp",
            "Remove the authenticator app, unless it is the last authenticator",
            "AuthDone",
            refusals=(409,),
            signed_in=True,
        ),
    },
    "v1/account/authenticators/recovery-codes": {
        "GET": _op("getRecoveryCodes", "The recovery codes", "AuthenticatorReply", refusals=(404,), signed_in=True),
        "POST": _op(
            "replaceRecoveryCodes",
            "Replace the recovery codes",
            "AuthenticatorReply",
            (400, "AuthInputErrors"),
            signed_in=True,
        ),
    },
    "v1/account/authenticators/webauthn": {
        "GET": _op(
            "startAddPasskey",
            "Options for adding a passkey",
            "PasskeyCreationOptions",
            refusals=(409,),
            signed_in=True,
            parameters=(_PASSWORDLESS,),
        ),
        "POST": _op(
            "addPasskey",
            "Add a passkey",
            "AuthenticatorReply",
            body=_object({"credential": BROWSER_JSON}, {"name": TEXT, "passwordless": BOOLEAN}),
            refusals=(409,),
            signed_in=True,
        ),
        "PUT": _op(
            "renamePasskey",
            "Rename a passkey",
            "AuthenticatorReply",
            body=_object({"id": INTEGER, "name": {"type": "string", "maxLength": 100}}),
            signed_in=True,
        ),
        "DELETE": _op(
            "removePasskeys",
            "Remove passkeys, unless that leaves no accepted authenticator",
            "AuthDone",
            body=_object({"authenticators": _list(INTEGER)}),
            refusals=(409,),
            signed_in=True,
        ),
    },
}

HEALTH_OPERATIONS: Mapping[str, LibraryOperation] = {
    "/health/live": LibraryOperation("getLiveness", "Whether the process is running", {200: "HealthReply"}),
    "/health/ready": LibraryOperation(
        "getReadiness",
        "Whether the database and the shared cache answer",
        {200: "HealthReply", 503: "HealthReply"},
    ),
}

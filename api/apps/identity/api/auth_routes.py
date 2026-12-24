"""The library sign-in routes the server exposes, and the account rules the library does not know about.

Only the browser client's routes listed here are served (session cookie and CSRF). Accounts come from
invitations, so there is no signup, phone, login-by-code or self-service email change. Each view runs in
one system-scoped transaction: it looks accounts up before any actor exists and writes tables only the
system may write.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
from functools import wraps
from typing import Any

from allauth.account.internal.stagekit import clear_login, get_pending_stage
from allauth.core.exceptions import ImmediateHttpResponse
from allauth.headless.base.response import ReauthenticationResponse
from allauth.headless.constants import Client
from allauth.headless.internal.decorators import mark_request_as_headless
from allauth.mfa.models import Authenticator
from django.http import HttpRequest, HttpResponseBase, JsonResponse
from django.utils import timezone

from apps.identity.api.app_code import ConfirmWithAppCodeView
from apps.identity.api.mfa_proof import latest_mfa_proof
from apps.identity.models import AppUser
from apps.identity.services.locking import lock_accounts
from apps.identity.services.mfa import SECOND_FACTORS, held_second_factors, satisfies_mfa_requirement
from apps.identity.signals import record_authenticator_added
from apps.platform.domain.errors import PermissionDeniedError, ValidationError
from apps.platform.http.errors import exception_response, json_error_response, method_not_allowed
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

View = Callable[..., HttpResponseBase]
Guard = Callable[[HttpRequest, AppUser], HttpResponseBase | None]


@dataclass(slots=True)
class _Refused(Exception):
    """Carries the refusal out of the transaction, so everything the view did is rolled back."""

    response: HttpResponseBase


def _password_is_proof_enough(user: AppUser) -> bool:
    return user.must_enroll_mfa and not held_second_factors(user)


def _password_only_before_enrolment(request: HttpRequest, user: AppUser) -> HttpResponseBase | None:
    """A stolen password must not be enough to replace the authenticators that protect against one."""
    if _password_is_proof_enough(user):
        return None
    return json_error_response(
        403,
        "mfa_reauthentication_required",
        "Confirm with your authenticator instead of your password.",
        request=request,
    )


def _accepted_proof(user: AppUser) -> frozenset[str]:
    # An account that still owes a passkey proves itself with the authenticator app it has.
    return SECOND_FACTORS if user.must_enroll_mfa else user.mfa_authenticator_types()


def _fresh_mfa_before_changing_authenticators(request: HttpRequest, user: AppUser) -> HttpResponseBase | None:
    if _password_is_proof_enough(user):
        return None
    if latest_mfa_proof(request, user, _accepted_proof(user), timezone.now()) is not None:
        return None
    # The library's own view, which has not run yet, would mark the request; its responses rely on it.
    mark_request_as_headless(request, Client.BROWSER)
    response: HttpResponseBase = ReauthenticationResponse(request)
    return response


def _passkey_required(request: HttpRequest) -> HttpResponseBase:
    return json_error_response(403, "passkey_required", "This account must use a passkey.", request=request)


def _no_app_codes_enrolment(request: HttpRequest, user: AppUser) -> HttpResponseBase | None:
    return _passkey_required(request) if user.requires_passkey else None


def _no_codes_once_a_passkey_is_held(request: HttpRequest, user: AppUser) -> HttpResponseBase | None:
    """Until then a code only opens a session that can do nothing but enrol the passkey."""
    if user.requires_passkey and Authenticator.Type.WEBAUTHN in held_second_factors(user):
        return _passkey_required(request)
    return None


def _one_authenticator_app(request: HttpRequest, user: AppUser) -> HttpResponseBase | None:
    if Authenticator.Type.TOTP not in held_second_factors(user):
        return None
    message = "This account already has an authenticator app."
    return json_error_response(409, "authenticator_exists", message, request=request)


def _only_when_signed_out(request: HttpRequest, user: AppUser) -> HttpResponseBase | None:
    """Signing in over an open session would leave that session's server record behind."""
    if not request.user.is_authenticated:
        return None
    return json_error_response(409, "already_signed_in", "Sign out first.", request=request)


@dataclass(frozen=True, slots=True)
class AuthRoute:
    """``guards`` run in order, by method, before the library view; the first refusal is the response."""

    guards: Mapping[str, tuple[Guard, ...]] = field(default_factory=dict)
    # Every write locks the account before the library touches its authenticators, so requests for one account
    # neither deadlock nor act on a state another is changing. Off where the body names the account.
    locks_account: bool = True
    changes_authenticators: bool = False
    # Served in place of the library's own view.
    view: View | None = None


_CHANGE = (_fresh_mfa_before_changing_authenticators,)

AUTH_ROUTES: Mapping[str, AuthRoute] = {
    "v1/config": AuthRoute(),
    "v1/auth/session": AuthRoute(),
    "v1/auth/login": AuthRoute(locks_account=False),
    "v1/auth/reauthenticate": AuthRoute({"POST": (_password_only_before_enrolment,)}),
    "v1/auth/password/request": AuthRoute(locks_account=False),
    "v1/auth/password/reset": AuthRoute(locks_account=False),
    "v1/auth/2fa/authenticate": AuthRoute({"POST": (_no_codes_once_a_passkey_is_held,)}),
    "v1/auth/2fa/reauthenticate": AuthRoute(
        {"POST": (_no_codes_once_a_passkey_is_held,)}, view=ConfirmWithAppCodeView.as_api_view(client=Client.BROWSER)
    ),
    "v1/auth/webauthn/authenticate": AuthRoute(),
    "v1/auth/webauthn/reauthenticate": AuthRoute(),
    "v1/auth/webauthn/login": AuthRoute({"POST": (_only_when_signed_out,)}, locks_account=False),
    "v1/account/password/change": AuthRoute({"POST": _CHANGE}),
    "v1/account/authenticators": AuthRoute(),
    "v1/account/authenticators/totp": AuthRoute(
        {
            "GET": (_no_app_codes_enrolment,),
            "POST": (_no_app_codes_enrolment, *_CHANGE, _one_authenticator_app),
            "DELETE": _CHANGE,
        },
        changes_authenticators=True,
    ),
    "v1/account/authenticators/recovery-codes": AuthRoute({"POST": _CHANGE}, changes_authenticators=True),
    "v1/account/authenticators/webauthn": AuthRoute(
        {"GET": _CHANGE, "POST": _CHANGE, "PUT": _CHANGE, "DELETE": _CHANGE}, changes_authenticators=True
    ),
}


def _account(request: HttpRequest, *, lock: bool) -> AppUser | None:
    """The signed-in account, or the one part-way through signing in."""
    if request.user.is_authenticated:
        user: Any = request.user
    else:
        stage = get_pending_stage(request)
        user = stage.login.user if stage is not None else None
    if user is None or user.pk is None:
        return None
    if lock:
        return lock_accounts(user.pk).get(user.pk)
    return AppUser.objects.filter(pk=user.pk).first()


def _offer_only_accepted_proof(request: HttpRequest, response: HttpResponseBase, user: AppUser) -> None:
    """The library lists every method it knows; leave out what the guards would refuse."""
    if response.status_code != 401 or not isinstance(response, JsonResponse):
        return
    body = json.loads(response.content)
    flows = body.get("data", {}).get("flows")
    if not isinstance(flows, list):
        return
    accepted: dict[str, Collection[str]] = {}
    if _no_codes_once_a_passkey_is_held(request, user) is not None:
        accepted["mfa_authenticate"] = {Authenticator.Type.WEBAUTHN}
    if not _password_is_proof_enough(user):
        accepted["mfa_reauthenticate"] = _accepted_proof(user)
        flows = [flow for flow in flows if flow.get("id") != "reauthenticate"]
    for flow in flows:
        if flow.get("id") in accepted:
            flow["types"] = [kind for kind in flow.get("types", []) if kind in accepted[flow["id"]]]
    body["data"]["flows"] = flows
    response.content = json.dumps(body)


def _last_authenticator(request: HttpRequest) -> HttpResponseBase:
    return json_error_response(
        409,
        "last_authenticator",
        "Add another authenticator before removing this one, or ask an administrator for MFA recovery.",
        request=request,
    )


def _run(route: AuthRoute, view: View, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponseBase:
    method = request.method or "GET"
    writing = method != "GET"
    changing = route.changes_authenticators and writing
    user = _account(request, lock=route.locks_account and writing)
    if user is not None and not request.user.is_authenticated and user.access_refusal() is not None:
        # Closed after its password was accepted: the library would still let the sign-in finish.
        clear_login(request)
        user = None
    if user is not None:
        for guard in route.guards.get(method, ()):
            refusal = guard(request, user)
            if refusal is not None:
                _offer_only_accepted_proof(request, refusal, user)
                raise _Refused(refusal)
    held = held_second_factors(user) if user is not None and changing else frozenset[str]()
    response = view(request, *args, **kwargs)
    if user is not None and changing:
        if method == "DELETE" and held and not satisfies_mfa_requirement(user):
            raise _Refused(_last_authenticator(request))
        if Authenticator.Type.TOTP not in held:
            # The library announces a new authenticator app only after the commit, where a failure would leave
            # the account enrolled in part.
            for app in Authenticator.objects.filter(user=user, type=Authenticator.Type.TOTP):
                record_authenticator_added(request, request.user, app)
    account = user or _account(request, lock=False)
    if account is not None:
        _offer_only_accepted_proof(request, response, account)
    return response


def _is_readable_json(request: HttpRequest) -> bool:
    """JSON can spell half of a character, which no password hash or database column can take."""
    if not request.body:
        return True
    try:
        json.dumps(json.loads(request.body), ensure_ascii=False).encode("utf-8")
    except (ValueError, RecursionError):
        return False
    return True


def protect(route: AuthRoute, view: View, methods: Collection[str]) -> View:
    @wraps(view)
    def protected(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponseBase:
        # The library checks a password or code before it looks at the method, so an unexpected method,
        # OPTIONS and HEAD included, would test one without passing the guards.
        if request.method not in methods:
            return method_not_allowed(request, methods)
        unreadable = json_error_response(400, "bad_request", "The request body is not valid JSON.", request=request)
        if not _is_readable_json(request):
            return unreadable
        try:
            with rls_transaction(SYSTEM_CONTEXT):
                # Answered inside the transaction, so the attempts it counted are kept.
                try:
                    return _run(route, view, request, *args, **kwargs)
                except ImmediateHttpResponse as immediate:
                    return immediate.response if isinstance(immediate.response, JsonResponse) else unreadable
                except (PermissionDeniedError, ValidationError) as refusal:
                    return exception_response(request, refusal)
        except _Refused as refusal:
            return refusal.response

    return protected

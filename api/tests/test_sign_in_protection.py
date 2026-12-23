"""Sign-in, authenticator and session rules, checked through the HTTP routes a browser uses."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import timedelta
from typing import Any
from urllib.parse import unquote

import pytest
from allauth.account.models import EmailAddress
from allauth.mfa.models import Authenticator
from allauth.mfa.totp.internal.auth import generate_totp_secret
from django.core import mail
from django.test import Client
from django.utils import timezone

from apps.identity.api.auth_routes import AUTH_ROUTES
from apps.identity.models import AppUser, Role, ScopeType, UserSession
from apps.identity.services.bootstrap import bootstrap_admin
from apps.identity.services.grants import GrantRequest, grant_role
from apps.identity.services.mfa import refresh_enrolment, require_passkey
from apps.platform.models import AuditEvent, RestoreTombstone
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.conftest import GOOD_PASSWORD, add_authenticator, app_code, record_mfa, sign_in

pytestmark = pytest.mark.django_db
MakeUser = Callable[..., AppUser]

TOTP, WEBAUTHN, CODES = Authenticator.Type.TOTP, Authenticator.Type.WEBAUTHN, Authenticator.Type.RECOVERY_CODES
TOTP_PATH = "/api/v1/account/authenticators/totp"
PASSKEY_PATH = "/api/v1/account/authenticators/webauthn"
NEW_PASSWORD = GOOD_PASSWORD + " changed"


def _send(client: Client, method: str, path: str, body: object | None = None) -> Any:
    return getattr(client, method)(path, json.dumps(body or {}), content_type="application/json")


def _with_password(user: AppUser) -> AppUser:
    with rls_transaction(SYSTEM_CONTEXT):
        user.set_password(GOOD_PASSWORD)
        user.save()
        EmailAddress.objects.create(user=user, email=user.email, verified=True, primary=True)
    return user


def _login(user: AppUser, password: str = GOOD_PASSWORD, client: Client | None = None) -> tuple[Client, Any]:
    client = client or Client()
    return client, _send(client, "post", "/api/v1/auth/login", {"email": user.email, "password": password})


def _code(response: Any) -> str:
    return str(response.json()["error"]["code"])


@pytest.fixture
def secret() -> str:
    return generate_totp_secret()


@pytest.fixture
def member(make_user: MakeUser, secret: str) -> AppUser:
    user = _with_password(make_user())
    add_authenticator(user, TOTP, secret)
    return user


def test_a_password_cannot_replace_an_enrolled_accounts_authenticators(member: AppUser) -> None:
    client = sign_in(member, step_up=False)
    refused = _send(client, "post", "/api/v1/auth/reauthenticate", {"password": GOOD_PASSWORD})
    assert (refused.status_code, _code(refused)) == (403, "mfa_reauthentication_required")

    record_mfa(client, member, method="password", type=None)
    for method, path, body in (
        ("delete", TOTP_PATH, {}),
        ("post", TOTP_PATH, {"code": "000000"}),
        ("post", PASSKEY_PATH, {"name": "x", "credential": {}}),
        ("delete", PASSKEY_PATH, {"authenticators": []}),
        ("post", "/api/v1/account/authenticators/recovery-codes", {}),
    ):
        response = _send(client, method, path, body)
        assert response.status_code == 401, path
        offered = response.json()["data"]["flows"]
        assert offered == [{"id": "mfa_reauthenticate", "types": ["totp"]}], path
    assert Authenticator.objects.filter(user=member).count() == 1


@pytest.mark.parametrize(
    "changes",
    [{"seconds_ago": 301}, {"seconds_ago": -60}, {"type": "recovery_codes"}, {"reauthenticated": False}],
)
def test_only_a_fresh_deliberate_mfa_check_counts(member: AppUser, changes: dict[str, Any]) -> None:
    add_authenticator(member, WEBAUTHN)
    client = sign_in(member, step_up=False)
    record_mfa(client, member, **changes)
    assert _send(client, "delete", TOTP_PATH).status_code == 401
    assert _code(_send(client, "post", "/api/v1/auth/step-up")) == "step_up_required"


def test_a_new_account_enrols_with_its_password(secret: str) -> None:
    user = _with_password(AppUser.objects.create_user("new@example.invalid"))
    client, response = _login(user)
    assert response.status_code == 200
    assert client.get("/api/v1/account/authenticators").status_code == 200
    assert client.get("/api/v1/grants").status_code == 403
    confirmed = _send(client, "post", "/api/v1/auth/reauthenticate", {"password": GOOD_PASSWORD})
    assert confirmed.status_code == 200
    shown = client.get(TOTP_PATH).json()["meta"]["secret"]
    added = _send(client, "post", TOTP_PATH, {"code": app_code(shown)})
    assert added.status_code == 200, added.content


def test_the_last_authenticator_app_cannot_be_removed(member: AppUser) -> None:
    client = sign_in(member)
    record_mfa(client, member)
    refused = _send(client, "delete", TOTP_PATH)
    assert (refused.status_code, _code(refused)) == (409, "last_authenticator")
    assert Authenticator.objects.filter(user=member, type=TOTP).exists()

    add_authenticator(member, WEBAUTHN)
    assert _send(client, "delete", TOTP_PATH).status_code == 200
    member.refresh_from_db()
    assert not member.must_enroll_mfa


def test_the_last_passkeys_cannot_be_removed_together(make_user: MakeUser) -> None:
    user = make_user()
    first, second = add_authenticator(user, WEBAUTHN), add_authenticator(user, WEBAUTHN)
    add_authenticator(user, CODES, "seed")
    client = sign_in(user)
    record_mfa(client, user, type="webauthn")
    refused = _send(client, "delete", PASSKEY_PATH, {"authenticators": [first.pk, second.pk]})
    assert (refused.status_code, _code(refused)) == (409, "last_authenticator")
    assert Authenticator.objects.filter(user=user, type=WEBAUTHN).count() == 2
    assert not AuditEvent.objects.filter(action="mfa.authenticator_removed").exists()

    assert _send(client, "delete", PASSKEY_PATH, {"authenticators": [first.pk]}).status_code == 200
    assert _send(client, "delete", PASSKEY_PATH, {"authenticators": [second.pk]}).status_code == 409


def test_an_authenticator_app_does_not_replace_a_required_passkey(member: AppUser) -> None:
    passkey = add_authenticator(member, WEBAUTHN)
    with rls_transaction(SYSTEM_CONTEXT):
        require_passkey(member, timezone.now())
    client = sign_in(member)
    record_mfa(client, member, type="webauthn")
    assert _send(client, "delete", PASSKEY_PATH, {"authenticators": [passkey.pk]}).status_code == 409


def test_passkey_accounts_cannot_use_or_enrol_an_authenticator_app(member: AppUser, secret: str) -> None:
    add_authenticator(member, WEBAUTHN)
    with rls_transaction(SYSTEM_CONTEXT):
        require_passkey(member, timezone.now())
    client, _ = _login(member)
    refused = _send(client, "post", "/api/v1/auth/2fa/authenticate", {"code": app_code(secret)})
    assert (refused.status_code, _code(refused)) == (403, "passkey_required")
    assert client.get("/api/v1/me").status_code == 401

    client = sign_in(member, step_up=False)
    record_mfa(client, member, type="totp")
    assert _code(_send(client, "post", "/api/v1/auth/step-up")) == "step_up_required"
    record_mfa(client, member, type="webauthn")
    assert _code(_send(client, "post", TOTP_PATH, {"code": app_code(secret)})) == "passkey_required"
    assert _send(client, "post", "/api/v1/auth/step-up").status_code == 200


def test_an_account_promoted_without_a_passkey_can_only_enrol_one(member: AppUser, secret: str) -> None:
    with rls_transaction(SYSTEM_CONTEXT):
        require_passkey(member, timezone.now())
    assert member.must_enroll_mfa
    client, _ = _login(member)
    assert _send(client, "post", "/api/v1/auth/2fa/authenticate", {"code": app_code(secret)}).status_code == 200
    assert _code(client.get("/api/v1/sessions")) == "mfa_enrollment_required"
    assert client.get(PASSKEY_PATH).status_code == 401  # needs a deliberate confirmation first
    refused = _send(client, "post", "/api/v1/auth/reauthenticate", {"password": GOOD_PASSWORD})
    assert _code(refused) == "mfa_reauthentication_required"
    assert _send(client, "post", "/api/v1/auth/2fa/reauthenticate", {"code": app_code(secret)}).status_code == 200
    assert client.get(PASSKEY_PATH).status_code == 200


def test_privileged_roles_require_a_passkey(make_user: MakeUser) -> None:
    admin, target = make_user(Role.SYSTEM_ADMIN), make_user()
    add_authenticator(target, TOTP, generate_totp_secret())
    grant_role(
        admin,
        GrantRequest(
            user_id=target.pk, role=Role.ACCESS_ADMINISTRATOR, scope_type=ScopeType.ORGANIZATION, reason="Joining"
        ),
    )
    target.refresh_from_db()
    assert (target.requires_passkey, target.must_enroll_mfa) == (True, True)
    assert bootstrap_admin("root@example.invalid", GOOD_PASSWORD, now=timezone.now()).user.requires_passkey


@pytest.mark.parametrize(
    "closed", [{"recovery_pending": True}, {"deactivated_at": timezone.now()}, {"is_active": False}]
)
def test_closed_accounts_can_neither_sign_in_nor_reset_a_password(
    member: AppUser, closed: dict[str, Any], django_capture_on_commit_callbacks: Any
) -> None:
    with django_capture_on_commit_callbacks(execute=True):
        _send(Client(), "post", "/api/v1/auth/password/request", {"email": member.email})
    key = _reset_key()
    mail.outbox.clear()
    with rls_transaction(SYSTEM_CONTEXT):
        AppUser.objects.filter(pk=member.pk).update(**closed)

    client, response = _login(member)
    assert response.status_code in {401, 403}
    assert client.get("/api/v1/auth/session").status_code == 401
    assert not UserSession.objects.exists()
    with django_capture_on_commit_callbacks(execute=True):
        assert _send(Client(), "post", "/api/v1/auth/password/request", {"email": member.email}).status_code == 200
    assert not [message for message in mail.outbox if "key=" in str(message.body)]
    reset = _send(Client(), "post", "/api/v1/auth/password/reset", {"key": key, "password": NEW_PASSWORD})
    assert reset.status_code == 400
    member.refresh_from_db()
    assert member.check_password(GOOD_PASSWORD)


def _reset_key() -> str:
    match = re.search(r"key=(\S+)", str(mail.outbox[-1].body))
    assert match
    return unquote(match.group(1))


def _ended(user: AppUser, reason: str) -> int:
    ended = UserSession.objects.filter(user=user, revoked_reason=reason)
    kept = RestoreTombstone.objects.filter(control_type="session_revoked", target_id__in=ended.values("pk"))
    assert kept.count() == ended.count()
    return ended.count()


def test_signing_out_ends_the_server_session(member: AppUser) -> None:
    client = sign_in(member)
    assert _send(client, "delete", "/api/v1/auth/session").status_code == 401
    assert _ended(member, "signed_out") == 1
    assert AuditEvent.objects.filter(action="auth.logout", actor_id=member.pk).count() == 1


def test_changing_a_password_ends_the_other_sessions_and_the_step_up(member: AppUser) -> None:
    other, client = sign_in(member), sign_in(member)
    record_mfa(client, member)
    changed = _send(
        client,
        "post",
        "/api/v1/account/password/change",
        {"current_password": GOOD_PASSWORD, "new_password": NEW_PASSWORD},
    )
    assert changed.status_code == 200, changed.content
    assert _ended(member, "password_changed") == 1
    assert other.get("/api/v1/me").status_code == 401
    assert client.get("/api/v1/me").json()["session"]["step_up_verified_at"] is None
    assert _code(_send(client, "post", "/api/v1/auth/step-up")) == "step_up_required"


def test_resetting_a_password_ends_every_session(member: AppUser, django_capture_on_commit_callbacks: Any) -> None:
    client = sign_in(member)
    with django_capture_on_commit_callbacks(execute=True):
        _send(Client(), "post", "/api/v1/auth/password/request", {"email": member.email})
    reset = _send(Client(), "post", "/api/v1/auth/password/reset", {"key": _reset_key(), "password": NEW_PASSWORD})
    assert reset.status_code == 401  # changed, but not signed in
    assert _ended(member, "password_reset") == 1
    assert client.get("/api/v1/me").status_code == 401


def test_completing_enrolment_ends_sessions_opened_with_the_password_alone(
    django_capture_on_commit_callbacks: Any,
) -> None:
    user = _with_password(AppUser.objects.create_user("new@example.invalid"))
    stolen, _ = _login(user)
    client, _ = _login(user)
    _send(client, "post", "/api/v1/auth/reauthenticate", {"password": GOOD_PASSWORD})
    shown = client.get(TOTP_PATH).json()["meta"]["secret"]
    with django_capture_on_commit_callbacks(execute=True):
        assert _send(client, "post", TOTP_PATH, {"code": app_code(shown)}).status_code == 200
    assert client.get("/api/v1/sessions").status_code == 200
    assert stolen.get("/api/v1/me").status_code == 401


def test_a_new_sign_in_never_continues_an_ended_session(member: AppUser, secret: str) -> None:
    client, _ = _login(member)
    _send(client, "post", "/api/v1/auth/2fa/authenticate", {"code": app_code(secret)})
    first = UserSession.objects.get()
    UserSession.objects.filter(pk=first.pk).update(last_seen_at=timezone.now() - timedelta(days=2))
    assert client.get("/api/v1/me").status_code == 401
    client, _ = _login(member, client=client)
    _send(client, "post", "/api/v1/auth/2fa/authenticate", {"code": app_code(secret)})
    assert client.get("/api/v1/me").status_code == 200
    first.refresh_from_db()
    assert first.revoked_at is not None
    assert UserSession.objects.filter(revoked_at__isnull=True).count() == 1


def test_signing_in_again_ends_the_session_it_replaces(member: AppUser) -> None:
    client = sign_in(member)
    client.force_login(member, backend="apps.identity.accounts.AccountBackend")
    assert client.get("/api/v1/me").status_code == 200
    assert _ended(member, "signed_in_again") == 1


def test_enrolment_state_follows_the_authenticators(member: AppUser) -> None:
    with rls_transaction(SYSTEM_CONTEXT):
        assert refresh_enrolment(member, timezone.now()) is True
        Authenticator.objects.filter(user=member).delete()
        assert refresh_enrolment(member, timezone.now()) is False
    assert member.must_enroll_mfa


@pytest.mark.parametrize("path", ["/api/v1/auth/login", "/api/v1/auth/password/request", "/api/v1/invitations/accept"])
@pytest.mark.parametrize(
    ("body", "content_type"),
    [
        (json.dumps({"email": "a" * 70_000}), "application/json"),
        ("email=a%40b.invalid", "application/x-www-form-urlencoded"),
        ("[" * 100, "application/json"),
    ],
)
def test_every_api_body_is_small_json(path: str, body: str, content_type: str) -> None:
    response = Client().post(path, body, content_type=content_type)
    assert response.status_code == 400
    assert response.json()["error"]["code"] in {"validation_failed", "bad_request"}


def test_a_negative_length_is_refused() -> None:
    response = Client().post("/api/v1/auth/login", "{}", content_type="application/json", CONTENT_LENGTH="-1")
    assert response.status_code == 400


@pytest.mark.parametrize("path", sorted(AUTH_ROUTES))
@pytest.mark.parametrize("method", ["OPTIONS", "HEAD"])
def test_no_unexpected_method_reaches_a_credential_check(member: AppUser, path: str, method: str) -> None:
    client = sign_in(member, step_up=False)
    body = json.dumps({"password": GOOD_PASSWORD})
    response = client.generic(method, f"/api/{path}", body, content_type="application/json")
    assert response.status_code == 405
    assert method not in response["Allow"]


@pytest.mark.parametrize("closed", [{"recovery_pending": True}, {"deactivated_at": timezone.now()}])
def test_an_account_closed_part_way_through_signing_in_cannot_finish(
    member: AppUser, secret: str, closed: dict[str, Any]
) -> None:
    client, response = _login(member)
    assert response.json()["data"]["flows"]
    with rls_transaction(SYSTEM_CONTEXT):
        AppUser.objects.filter(pk=member.pk).update(**closed)
    assert _send(client, "post", "/api/v1/auth/2fa/authenticate", {"code": app_code(secret)}).status_code == 401
    assert not UserSession.objects.exists()
    with rls_transaction(SYSTEM_CONTEXT):
        AppUser.objects.filter(pk=member.pk).update(recovery_pending=False, deactivated_at=None)
    assert client.get("/api/v1/me").status_code == 401


def test_a_closed_account_gets_the_mail_an_unknown_address_gets(
    member: AppUser, django_capture_on_commit_callbacks: Any
) -> None:
    with rls_transaction(SYSTEM_CONTEXT):
        AppUser.objects.filter(pk=member.pk).update(recovery_pending=True)
    for address in (member.email, "nobody@example.invalid"):
        with django_capture_on_commit_callbacks(execute=True):
            _send(Client(), "post", "/api/v1/auth/password/request", {"email": address})
    closed, unknown = mail.outbox
    assert closed.subject == unknown.subject
    assert str(closed.body).replace(member.email, "") == str(unknown.body).replace("nobody@example.invalid", "")


def test_enrolment_is_recorded_in_the_request_that_adds_the_app(
    make_user: MakeUser, django_capture_on_commit_callbacks: Any
) -> None:
    user = _with_password(make_user())
    with rls_transaction(SYSTEM_CONTEXT):
        refresh_enrolment(user, timezone.now())
    client, _ = _login(user)
    assert _send(client, "post", "/api/v1/auth/reauthenticate", {"password": GOOD_PASSWORD}).status_code == 200
    code = app_code(client.get(TOTP_PATH).json()["meta"]["secret"])
    with django_capture_on_commit_callbacks() as announced:
        assert _send(client, "post", TOTP_PATH, {"code": code}).status_code == 200
    added = AuditEvent.objects.filter(action="mfa.authenticator_added", metadata__authenticator_type="totp")
    user.refresh_from_db()
    assert (user.must_enroll_mfa, added.count()) == (False, 1)
    for callback in announced:
        callback()
    assert added.count() == 1


def test_a_second_authenticator_app_is_a_conflict(member: AppUser, secret: str) -> None:
    client = sign_in(member)
    record_mfa(client, member, type="totp")
    response = _send(client, "post", TOTP_PATH, {"code": app_code(secret)})
    assert (response.status_code, _code(response)) == (409, "authenticator_exists")


@pytest.mark.parametrize("password", ["\ud800", "\udfff tail"])
def test_text_that_is_not_valid_unicode_is_refused(password: str) -> None:
    response = _send(Client(), "post", "/api/v1/auth/login", {"email": "a@example.invalid", "password": password})
    assert (response.status_code, _code(response)) == (400, "bad_request")


def test_a_passkey_cannot_open_a_second_sign_in_over_the_first(member: AppUser) -> None:
    client = sign_in(member)
    response = _send(client, "post", "/api/v1/auth/webauthn/login", {"credential": {}})
    assert (response.status_code, _code(response)) == (409, "already_signed_in")


def test_a_passkey_account_is_offered_only_its_passkey(member: AppUser) -> None:
    add_authenticator(member, WEBAUTHN)
    with rls_transaction(SYSTEM_CONTEXT):
        require_passkey(member, timezone.now())
    _, response = _login(member)
    offered = {flow["id"]: flow.get("types") for flow in response.json()["data"]["flows"]}
    assert offered["mfa_authenticate"] == ["webauthn"]

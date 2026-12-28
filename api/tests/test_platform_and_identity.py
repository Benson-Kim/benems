from __future__ import annotations

import json
import re
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from django.db import DatabaseError, IntegrityError, OperationalError, connection, transaction
from django.test import Client, RequestFactory, override_settings
from django.utils import timezone

from apps.identity.domain.policy import RULES, Action
from apps.identity.models import AppUser, Role, RoleGrant, ScopeType, UserSession
from apps.identity.services.bootstrap import without_an_approver
from apps.platform.domain.errors import IdempotencyConflictError
from apps.platform.models import AuditEvent, IdempotencyRecord
from apps.platform.services.audit import (
    GENESIS_HASH,
    canonical_event_hash,
    record_audit_event,
    verify_audit_chain,
)
from apps.platform.services.idempotency import Access, compute_request_hash, lookup_idempotency, store_idempotency
from apps.platform.services.ratelimit import check_rate_limit, extract_client_ip, hash_ip
from apps.platform.services.rls import SYSTEM_CONTEXT, ActorContext, rls_transaction
from tests.conftest import BACKEND, grant

factory = RequestFactory()


@pytest.mark.parametrize(
    ("count", "forwarded", "remote", "expected"),
    [
        (0, "198.51.100.7", "10.0.0.5", "10.0.0.5"),
        (1, "198.51.100.7", "10.0.0.5", "198.51.100.7"),
        (1, "spoofed, 198.51.100.7", "10.0.0.5", "198.51.100.7"),
        (2, "198.51.100.7, 10.0.0.9", "10.0.0.5", "198.51.100.7"),
        (2, "198.51.100.7", "10.0.0.5", "10.0.0.5"),
        (1, "not-an-ip", "10.0.0.5", "10.0.0.5"),
        (1, "", "10.0.0.5", "10.0.0.5"),
    ],
)
def test_extract_client_ip(count: int, forwarded: str, remote: str, expected: str) -> None:
    request = factory.get("/", HTTP_X_FORWARDED_FOR=forwarded, REMOTE_ADDR=remote)
    with override_settings(TRUSTED_PROXY_COUNT=count):
        assert extract_client_ip(request) == expected


def test_extract_client_ip_returns_none_without_a_valid_address() -> None:
    assert extract_client_ip(factory.get("/", REMOTE_ADDR="garbage")) is None


def test_hash_ip_is_keyed_and_stable() -> None:
    assert hash_ip("198.51.100.7") == hash_ip("198.51.100.7")
    assert hash_ip("198.51.100.7") != hash_ip("198.51.100.8")
    assert len(hash_ip("198.51.100.7")) == 64
    assert hash_ip(None) == ""


@pytest.mark.django_db
def test_audit_events_form_a_hash_chain() -> None:
    first = record_audit_event(action="auth.login", resource_type="user", outcome="success", metadata={"a": 1})
    second = record_audit_event(action="auth.logout", resource_type="user", outcome="success")
    assert first.prev_hash == GENESIS_HASH
    assert second.prev_hash == first.event_hash
    assert first.event_hash == canonical_event_hash(
        sequence=1,
        prev_hash=first.prev_hash,
        event_id=first.id,
        created_at=first.created_at,
        actor_id=first.actor_id,
        actor_role=first.actor_role,
        action=first.action,
        resource_type=first.resource_type,
        resource_id=first.resource_id,
        outcome=first.outcome,
        policy_id=first.policy_id,
        request_id=first.request_id,
        ip_hash=first.ip_hash,
        metadata=first.metadata,
    )
    assert AuditEvent.objects.count() == 2


@pytest.mark.django_db
def test_a_clock_running_behind_does_not_break_the_chain(monkeypatch: pytest.MonkeyPatch) -> None:
    ahead = record_audit_event(action="a", resource_type="r", outcome="success")
    behind = ahead.created_at - timedelta(seconds=5)
    monkeypatch.setattr("apps.platform.services.audit.timezone.now", lambda: behind)
    second = record_audit_event(action="b", resource_type="r", outcome="success")
    third = record_audit_event(action="c", resource_type="r", outcome="success")
    assert (second.prev_hash, third.prev_hash) == (ahead.event_hash, second.event_hash)
    assert [ahead.sequence, second.sequence, third.sequence] == [1, 2, 3]
    assert verify_audit_chain() == (3, None)
    monkeypatch.setattr("apps.platform.services.audit.VERIFY_BATCH", 2)
    assert verify_audit_chain() == (3, None)


@pytest.mark.django_db
def test_chain_verification_names_a_tampered_event() -> None:
    record_audit_event(action="a", resource_type="r", outcome="success")
    second = record_audit_event(action="b", resource_type="r", outcome="success")
    if connection.vendor == "postgresql":
        # Simulate tampering by someone able to switch the append-only guard off; rolled back after the test.
        with connection.cursor() as cursor:
            cursor.execute("ALTER TABLE platform_auditevent DISABLE TRIGGER platform_auditevent_worm")
    AuditEvent.objects.filter(pk=second.pk).update(metadata={"changed": True})
    assert verify_audit_chain() == (1, str(second.pk))


@pytest.mark.django_db
def test_audit_chain_refuses_a_fork() -> None:
    first = record_audit_event(action="a", resource_type="r", outcome="success")
    with pytest.raises(IntegrityError), transaction.atomic():
        AuditEvent.objects.create(
            action="forged",
            resource_type="r",
            outcome="success",
            prev_hash=first.prev_hash,
            event_hash="f" * 64,
        )


@pytest.mark.django_db
def test_audit_refuses_an_unknown_outcome() -> None:
    with pytest.raises(ValueError, match="outcome"):
        record_audit_event(action="x", resource_type="y", outcome="maybe")


@pytest.mark.django_db
def test_idempotency_replays_and_refuses_a_different_payload() -> None:
    access = Access(uuid.uuid4())
    path = "/api/v1/things"

    def lookup(request_hash: str) -> IdempotencyRecord | None:
        return lookup_idempotency(access=access, key="key-1", method="POST", path=path, request_hash=request_hash)

    def store(request_hash: str, body: dict[str, int]) -> tuple[IdempotencyRecord, bool]:
        return store_idempotency(
            access=access,
            key="key-1",
            method="POST",
            path=path,
            request_hash=request_hash,
            status_code=201,
            response_body=body,
        )

    request_hash = compute_request_hash("POST", path, {"name": "a"}, access)
    assert lookup(request_hash) is None
    assert store(request_hash, {"id": 1})[1] is True
    assert store(request_hash, {"id": 1})[1] is False
    replay = lookup(request_hash)
    assert replay is not None
    assert replay.response_body == {"id": 1}
    other_hash = compute_request_hash("POST", path, {"name": "b"}, access)
    with pytest.raises(IdempotencyConflictError):
        lookup(other_hash)
    with pytest.raises(IdempotencyConflictError):
        store(other_hash, {})


@pytest.mark.django_db
def test_an_expired_reply_gives_up_its_key_but_stays_for_the_purge() -> None:
    actor, path = uuid.uuid4(), "/api/v1/things"
    access = Access(actor)

    def store(name: str, ttl: timedelta) -> bool:
        return store_idempotency(
            access=access,
            key="key-1",
            method="POST",
            path=path,
            request_hash=compute_request_hash("POST", path, {"name": name}, access),
            status_code=201,
            response_body={"name": name},
            ttl=ttl,
        )[1]

    assert [store("a", timedelta(0)), store("b", timedelta(0)), store("c", timedelta(hours=1))] == [True] * 3
    stored = IdempotencyRecord.objects.filter(actor_id=actor)
    assert sorted(record.response_body["name"] for record in stored) == ["a", "b", "c"]
    assert stored.get(key="key-1").response_body == {"name": "c"}


@pytest.mark.django_db
def test_rate_limit_allows_up_to_the_limit_per_window() -> None:
    assert [check_rate_limit("login:198.51.100.7", 3, 60) for _ in range(4)] == [True, True, True, False]
    assert check_rate_limit("login:198.51.100.8", 3, 60) is True


@pytest.mark.django_db
def test_app_user_email_is_lowercased_and_unique_case_insensitively() -> None:
    user = AppUser.objects.create_user("  Mixed@Example.INVALID ")
    assert user.email == "mixed@example.invalid"
    assert user.has_usable_password() is False
    assert user.must_enroll_mfa is True
    assert user.authorization_revision == 1
    with pytest.raises(IntegrityError), transaction.atomic():
        AppUser.objects.create_user("MIXED@example.invalid")


@pytest.mark.django_db
@pytest.mark.parametrize(
    "overrides",
    [
        {"role": Role.GRADUATE, "scope_type": ScopeType.ORGANIZATION},
        {"role": Role.SCHOOL_REPRESENTATIVE, "scope_type": ScopeType.ORGANIZATION},
        {"include_descendants": True, "scope_type": ScopeType.SCHOOL},
        {"self_approved": True},
        {"valid_until_before_from": True},
    ],
)
def test_role_grant_constraints(overrides: dict[str, object]) -> None:
    user = AppUser.objects.create_user("holder@example.invalid")
    now = timezone.now()
    fields: dict[str, object] = {
        "user": user,
        "role": Role.RECORDS_STEWARD,
        "scope_type": ScopeType.EVENT,
        "scope_id": uuid.uuid4(),
        "valid_from": now,
    }
    if overrides.pop("self_approved", False):
        fields["approved_by"] = user
    if overrides.pop("valid_until_before_from", False):
        fields["valid_until"] = now - timedelta(days=1)
    fields.update(overrides)
    with pytest.raises(DatabaseError), rls_transaction(SYSTEM_CONTEXT), without_an_approver(), transaction.atomic():
        RoleGrant.objects.create(**fields)


@pytest.mark.django_db
def test_role_grant_allows_one_active_grant_per_scope() -> None:
    user = AppUser.objects.create_user("holder@example.invalid")
    grant(user, Role.SYSTEM_ADMIN)
    with pytest.raises(IntegrityError):
        grant(user, Role.SYSTEM_ADMIN)


WHO_MAY_CHAT = Path(__file__).parent / "chat" / "who_may_chat.json"
UI_ROLE_DEFINITIONS = Path(__file__).resolve().parents[2] / "ui" / "src" / "lib" / "roleDefinitions.ts"


@pytest.mark.skipif(not UI_ROLE_DEFINITIONS.exists(), reason="UI sources not present")
def test_role_choices_match_the_ui_role_list() -> None:
    """The UI role list is the source; the server's choices must name exactly the same roles."""
    source = UI_ROLE_DEFINITIONS.read_text(encoding="utf-8")
    ui_names = re.findall(r"^\s+name: '([^']+)',$", source, flags=re.MULTILINE)
    assert len(ui_names) == 28
    assert sorted(ui_names) == sorted(role.value for role in Role)


def test_the_roles_that_may_chat_match_the_list_the_ui_compares_itself_with() -> None:
    listed = json.loads(WHO_MAY_CHAT.read_text(encoding="utf-8"))
    chat = {action.value: sorted(RULES[action].roles) for action in Action if action.value.startswith("chat.")}
    assert chat == listed


def test_session_expiry_rules_use_the_given_clock() -> None:
    now = datetime(2027, 1, 4, 9, 0, tzinfo=UTC)
    user = AppUser(email="clock@example.invalid", authorization_revision=3)
    session = UserSession(
        user=user,
        authorization_revision=3,
        is_privileged=True,
        created_at=now,
        last_seen_at=now,
        absolute_expires_at=now + timedelta(hours=8),
    )
    assert session.expiry_reason(user, now + timedelta(minutes=20)) is None
    assert session.expiry_reason(user, now + timedelta(minutes=20, seconds=1)) == "idle_timeout"
    session.last_seen_at = now + timedelta(hours=8)
    assert session.expiry_reason(user, now + timedelta(hours=8)) == "absolute_timeout"
    user.authorization_revision = 4
    assert session.expiry_reason(user, now) == "authorization_changed"


def test_account_access_refusal() -> None:
    assert AppUser(email="a@example.invalid").access_refusal() is None
    assert AppUser(email="a@example.invalid", is_active=False).access_refusal() == "account_inactive"
    assert AppUser(email="a@example.invalid", deactivated_at=timezone.now()).access_refusal() == "account_inactive"
    assert AppUser(email="a@example.invalid", recovery_pending=True).access_refusal() == "account_recovery_pending"


@pytest.fixture
def signed_in() -> tuple[Client, AppUser]:
    user = AppUser.objects.create_user("member@example.invalid", must_enroll_mfa=False)
    client = Client()
    client.force_login(user, backend=BACKEND)
    return client, user


@pytest.mark.django_db
def test_session_is_registered_at_sign_in(signed_in: tuple[Client, AppUser]) -> None:
    client, user = signed_in
    record = UserSession.objects.get(user=user)
    assert record.authorization_revision == 1
    assert record.is_privileged is False
    assert record.absolute_expires_at - record.created_at == timedelta(seconds=86400)
    assert client.get("/health/live").status_code == 200
    assert UserSession.objects.count() == 1


@pytest.mark.django_db
def test_an_unregistered_session_is_refused(signed_in: tuple[Client, AppUser]) -> None:
    client, user = signed_in
    UserSession.objects.filter(user=user).delete()
    response = client.get("/health/live")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "session_invalid"
    assert not UserSession.objects.exists()


@pytest.mark.django_db
def test_a_rotated_session_key_follows_its_record_and_needs_step_up_again(
    signed_in: tuple[Client, AppUser],
) -> None:
    client, user = signed_in
    UserSession.objects.filter(user=user).update(session_key_hash="0" * 64, mfa_verified_at=timezone.now())
    assert client.get("/health/live").status_code == 200
    record = UserSession.objects.get(user=user)
    assert record.session_key_hash != "0" * 64
    assert record.mfa_verified_at is None


@pytest.mark.django_db
def test_a_session_never_used_after_sign_in_is_still_revocable() -> None:
    user = AppUser.objects.create_user("member@example.invalid", must_enroll_mfa=False)
    first, dormant = Client(), Client()
    for client in (first, dormant):
        client.force_login(user, backend=BACKEND)
    response = first.post(
        "/api/v1/sessions/revoke-others",
        {},
        content_type="application/json",
        headers={"Idempotency-Key": "revoke-dormant-1"},
    )
    assert response.status_code == 200, response.json()
    assert response.json()["revoked"] == 1
    assert dormant.get("/api/v1/me").json()["error"]["code"] == "session_revoked"


@pytest.mark.django_db
def test_refusals_carry_the_security_headers(signed_in: tuple[Client, AppUser]) -> None:
    client, user = signed_in
    UserSession.objects.filter(user=user).update(revoked_at=timezone.now(), revoked_reason="admin")
    response = client.get("/api/v1/me")
    assert response.status_code == 401
    assert response["Cache-Control"] == "no-store, private"
    assert response["X-Frame-Options"] == "DENY"
    assert "Content-Security-Policy" in response
    assert "Permissions-Policy" in response


@pytest.mark.django_db
def test_database_outage_during_the_session_check_is_a_retryable_503(
    signed_in: tuple[Client, AppUser], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _ = signed_in

    def down(*args: object, **kwargs: object) -> None:
        raise OperationalError("connection refused")

    monkeypatch.setattr("apps.platform.http.middleware.resolve_session", down)
    response = client.get("/api/v1/me")
    assert response.status_code == 503
    assert response["Retry-After"] == "5"
    assert response.json()["error"]["code"] == "service_unavailable"


@pytest.mark.django_db
def test_unenrolled_account_reaches_only_sign_in_and_enrolment() -> None:
    user = AppUser.objects.create_user("new@example.invalid")
    client = Client()
    client.force_login(user, backend=BACKEND)
    assert client.get("/api/v1/me").status_code == 200
    assert client.get("/api/v1/auth/session").status_code == 200
    for path in ("/api/v1/sessions", "/api/v1/grants", "/api/v1/account/email"):
        response = client.get(path)
        assert response.status_code == 403, path
        assert response.json()["error"]["code"] == "mfa_enrollment_required"
    step_up = client.post("/api/v1/auth/step-up", {}, content_type="application/json")
    assert step_up.json()["error"]["code"] == "mfa_enrollment_required"


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"authorization_revision": 2}, "authorization_changed"),
        ({"recovery_pending": True}, "account_recovery_pending"),
    ],
)
def test_account_changes_end_the_session(
    signed_in: tuple[Client, AppUser], change: dict[str, object], code: str
) -> None:
    client, user = signed_in
    client.get("/health/live")
    with rls_transaction(SYSTEM_CONTEXT):
        AppUser.objects.filter(pk=user.pk).update(**change)
    response = client.get("/health/live")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == code
    assert client.get("/health/live").status_code == 200  # flushed: now anonymous


@pytest.mark.django_db
def test_idle_session_expires(signed_in: tuple[Client, AppUser]) -> None:
    client, user = signed_in
    client.get("/health/live")
    UserSession.objects.filter(user=user).update(last_seen_at=timezone.now() - timedelta(seconds=3601))
    response = client.get("/health/live")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "session_expired"
    assert UserSession.objects.get(user=user).revoked_reason == "idle_timeout"


@pytest.mark.django_db
def test_privileged_session_has_the_shorter_limits() -> None:
    admin = AppUser.objects.create_user("admin@example.invalid", is_staff=True, must_enroll_mfa=False)
    client = Client()
    client.force_login(admin, backend=BACKEND)
    client.get("/health/live")
    record = UserSession.objects.get(user=admin)
    assert record.is_privileged is True
    assert record.absolute_expires_at - record.created_at == timedelta(seconds=28800)
    UserSession.objects.filter(pk=record.pk).update(last_seen_at=timezone.now() - timedelta(seconds=1201))
    assert client.get("/health/live").status_code == 401


@pytest.mark.django_db
def test_revoked_session_is_refused(signed_in: tuple[Client, AppUser]) -> None:
    client, user = signed_in
    client.get("/health/live")
    UserSession.objects.filter(user=user).update(revoked_at=timezone.now(), revoked_reason="admin")
    response = client.get("/health/live")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "session_revoked"


@pytest.mark.production_database
@pytest.mark.django_db
def test_rls_transaction_sets_transaction_local_settings() -> None:
    if connection.vendor != "postgresql":
        pytest.skip("Needs the production database engine")
    actor = uuid.uuid4()
    ctx = ActorContext(actor_id=actor, role="Records steward", scope_kind="EVENT", scope_ref="e1")
    with rls_transaction(ctx), connection.cursor() as cursor:
        cursor.execute("SELECT app_actor_id(), app_is_system()")
        assert cursor.fetchone() == (actor, False)
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_setting('app.actor_id', true)")
        row = cursor.fetchone()
        assert row is not None
        assert row[0] in (None, "")


@pytest.mark.production_database
@pytest.mark.django_db
def test_audit_events_cannot_be_changed_or_deleted() -> None:
    """Under RLS no role may update or delete audit rows; roles that bypass RLS hit the WORM trigger (42501)."""
    if connection.vendor != "postgresql":
        pytest.skip("Needs the production database engine")
    event = record_audit_event(action="auth.login", resource_type="user", outcome="success")

    def attempt(change: Callable[[], object]) -> str:
        try:
            with rls_transaction(SYSTEM_CONTEXT):
                result = change()
        except DatabaseError as exc:
            return "trigger" if getattr(exc.__cause__, "sqlstate", None) == "42501" else f"error {exc}"
        changed = result if isinstance(result, int) else result[0]  # type: ignore[index]
        return "no rows" if changed == 0 else "changed"

    assert attempt(lambda: AuditEvent.objects.filter(pk=event.pk).update(action="tampered")) in {"trigger", "no rows"}
    assert attempt(lambda: AuditEvent.objects.filter(pk=event.pk).delete()) in {"trigger", "no rows"}
    with rls_transaction(SYSTEM_CONTEXT):
        assert AuditEvent.objects.get(pk=event.pk).action == "auth.login"


@pytest.mark.django_db
def test_a_system_idempotency_key_is_unique_too() -> None:
    access, path = Access(None), "/api/v1/things"

    def store(request_hash: str) -> tuple[IdempotencyRecord, bool]:
        return store_idempotency(
            access=access,
            key="key-1",
            method="POST",
            path=path,
            request_hash=request_hash,
            status_code=201,
            response_body={},
        )

    first = compute_request_hash("POST", path, {"name": "a"}, access)
    assert store(first)[1] is True
    assert store(first)[1] is False
    with pytest.raises(IdempotencyConflictError):
        store(compute_request_hash("POST", path, {"name": "b"}, access))
    assert IdempotencyRecord.objects.filter(actor_id=None).count() == 1

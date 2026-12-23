from __future__ import annotations

import re
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from cryptography.fernet import Fernet, InvalidToken
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.test import Client, RequestFactory, override_settings
from django.utils import timezone

from apps.identity.adapters import BenemsAccountAdapter, BenemsMFAAdapter
from apps.identity.models import AppUser, Role, RoleGrant, ScopeType, UserSession
from apps.platform.domain.errors import IdempotencyConflictError
from apps.platform.models import AuditEvent, IdempotencyRecord
from apps.platform.services.audit import GENESIS_HASH, canonical_event_hash, record_audit_event
from apps.platform.services.idempotency import compute_request_hash, lookup_idempotency, store_idempotency
from apps.platform.services.ratelimit import check_rate_limit, extract_client_ip, hash_ip
from apps.platform.services.rls import SYSTEM_CONTEXT, ActorContext, rls_transaction

factory = RequestFactory()


def _key() -> str:
    return Fernet.generate_key().decode("ascii")


# MFA secrets at rest


def test_mfa_adapter_encrypts_and_round_trips() -> None:
    adapter = BenemsMFAAdapter()
    ciphertext = adapter.encrypt("JBSWY3DPEHPK3PXP")
    assert "JBSWY3DPEHPK3PXP" not in ciphertext
    assert adapter.decrypt(ciphertext) == "JBSWY3DPEHPK3PXP"


def test_mfa_adapter_decrypts_with_a_rotated_out_key() -> None:
    old, new = _key(), _key()
    with override_settings(MFA_ENCRYPTION_KEYS=[old]):
        ciphertext = BenemsMFAAdapter().encrypt("seed")
    with override_settings(MFA_ENCRYPTION_KEYS=[new, old]):
        assert BenemsMFAAdapter().decrypt(ciphertext) == "seed"


def test_mfa_adapter_refuses_ciphertext_from_an_unknown_key() -> None:
    with override_settings(MFA_ENCRYPTION_KEYS=[_key()]):
        ciphertext = BenemsMFAAdapter().encrypt("seed")
    with override_settings(MFA_ENCRYPTION_KEYS=[_key()]), pytest.raises(InvalidToken):
        BenemsMFAAdapter().decrypt(ciphertext)


def test_mfa_adapter_never_passes_plaintext_through() -> None:
    with pytest.raises(InvalidToken):
        BenemsMFAAdapter().decrypt("JBSWY3DPEHPK3PXP")


# Account adapter


def test_account_adapter_closes_signup_and_normalizes_email() -> None:
    adapter = BenemsAccountAdapter()
    assert adapter.is_open_for_signup(factory.get("/")) is False
    assert adapter.clean_email("  Person@Example.INVALID ") == "person@example.invalid"


@override_settings(TRUSTED_PROXY_COUNT=2)
def test_account_adapter_client_ip_survives_a_short_forwarded_header() -> None:
    request = factory.get("/", HTTP_X_FORWARDED_FOR="203.0.113.9", REMOTE_ADDR="10.0.0.5")
    assert BenemsAccountAdapter().get_client_ip(request) == "10.0.0.5"


def test_consume_dummy_password_hash_runs() -> None:
    BenemsAccountAdapter().consume_dummy_password_hash("anything at all")


# Client IP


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


# Platform services


@pytest.mark.django_db
def test_audit_events_form_a_hash_chain() -> None:
    first = record_audit_event(action="auth.login", resource_type="user", outcome="success", metadata={"a": 1})
    second = record_audit_event(action="auth.logout", resource_type="user", outcome="success")
    assert first.prev_hash == GENESIS_HASH
    assert second.prev_hash == first.event_hash
    assert first.event_hash == canonical_event_hash(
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
    actor = uuid.uuid4()
    path = "/api/v1/things"

    def lookup(request_hash: str) -> IdempotencyRecord | None:
        return lookup_idempotency(actor_id=actor, key="key-1", method="POST", path=path, request_hash=request_hash)

    def store(request_hash: str, body: dict[str, int]) -> IdempotencyRecord:
        return store_idempotency(
            actor_id=actor,
            key="key-1",
            method="POST",
            path=path,
            request_hash=request_hash,
            status_code=201,
            response_body=body,
        )

    request_hash = compute_request_hash("POST", path, {"name": "a"})
    assert lookup(request_hash) is None
    store(request_hash, {"id": 1})
    replay = lookup(request_hash)
    assert replay is not None
    assert replay.response_body == {"id": 1}
    other_hash = compute_request_hash("POST", path, {"name": "b"})
    with pytest.raises(IdempotencyConflictError):
        lookup(other_hash)
    with pytest.raises(IdempotencyConflictError):
        store(other_hash, {})


@pytest.mark.django_db
def test_rate_limit_allows_up_to_the_limit_per_window() -> None:
    assert [check_rate_limit("login:198.51.100.7", 3, 60) for _ in range(4)] == [True, True, True, False]
    assert check_rate_limit("login:198.51.100.8", 3, 60) is True


# Identity models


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
    approver = AppUser.objects.create_user("approver@example.invalid")
    now = timezone.now()
    fields: dict[str, object] = {
        "user": user,
        "role": Role.RECORDS_STEWARD,
        "scope_type": ScopeType.EVENT,
        "scope_id": uuid.uuid4(),
        "approved_by": approver,
        "valid_from": now,
    }
    if overrides.pop("self_approved", False):
        fields["approved_by"] = user
    if overrides.pop("valid_until_before_from", False):
        fields["valid_until"] = now - timedelta(days=1)
    fields.update(overrides)
    with pytest.raises(IntegrityError), transaction.atomic():
        RoleGrant.objects.create(**fields)


@pytest.mark.django_db
def test_role_grant_allows_one_active_grant_per_scope() -> None:
    user = AppUser.objects.create_user("holder@example.invalid")
    RoleGrant.objects.create(user=user, role=Role.SYSTEM_ADMIN, scope_type=ScopeType.ORGANIZATION)
    with pytest.raises(IntegrityError), transaction.atomic():
        RoleGrant.objects.create(user=user, role=Role.SYSTEM_ADMIN, scope_type=ScopeType.ORGANIZATION)


UI_ROLE_DEFINITIONS = Path(__file__).resolve().parents[2] / "ui" / "src" / "lib" / "roleDefinitions.ts"


@pytest.mark.skipif(not UI_ROLE_DEFINITIONS.exists(), reason="UI sources not present")
def test_role_choices_match_the_ui_role_list() -> None:
    """The UI role list is the source; the server's choices must name exactly the same roles."""
    source = UI_ROLE_DEFINITIONS.read_text(encoding="utf-8")
    ui_names = re.findall(r"^\s+name: '([^']+)',$", source, flags=re.MULTILINE)
    assert len(ui_names) == 21
    assert sorted(ui_names) == sorted(Role.values)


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


# Session security middleware


@pytest.fixture
def signed_in() -> tuple[Client, AppUser]:
    user = AppUser.objects.create_user("member@example.invalid")
    client = Client()
    client.force_login(user, backend="django.contrib.auth.backends.ModelBackend")
    return client, user


@pytest.mark.django_db
def test_first_authenticated_request_binds_a_user_session(signed_in: tuple[Client, AppUser]) -> None:
    client, user = signed_in
    assert client.get("/health/live").status_code == 200
    record = UserSession.objects.get(user=user)
    assert record.authorization_revision == 1
    assert record.is_privileged is False
    assert record.absolute_expires_at - record.created_at == timedelta(seconds=86400)
    assert client.get("/health/live").status_code == 200
    assert UserSession.objects.count() == 1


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
    admin = AppUser.objects.create_user("admin@example.invalid", is_staff=True)
    client = Client()
    client.force_login(admin, backend="django.contrib.auth.backends.ModelBackend")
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


# PostgreSQL row-level security


@pytest.mark.postgres
@pytest.mark.django_db
def test_rls_transaction_sets_transaction_local_settings() -> None:
    if connection.vendor != "postgresql":
        pytest.skip("Needs PostgreSQL")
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


@pytest.mark.postgres
@pytest.mark.django_db
def test_audit_events_cannot_be_changed_or_deleted() -> None:
    """Under RLS no role may update or delete audit rows; roles that bypass RLS hit the WORM trigger (42501)."""
    if connection.vendor != "postgresql":
        pytest.skip("Needs PostgreSQL")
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

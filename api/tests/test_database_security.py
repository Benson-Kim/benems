"""Database-enforced security on PostgreSQL: row-level security, the audit WORM trigger, and the
constraints that back the application's invariants. Skipped on any other database."""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from datetime import timedelta

import pytest
from django.db import DatabaseError, IntegrityError, connection, connections, transaction
from django.test import Client
from django.utils import timezone

from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import (
    AccessRequest,
    AppUser,
    Invitation,
    MfaRecoveryRequest,
    RoleGrant,
    ScopeNode,
    UserSession,
)
from apps.identity.services.grants import disable_user
from apps.identity.services.invitations import accept_invitation, token_digest
from apps.platform.domain.errors import ConflictError, ValidationError
from apps.platform.models import AuditEvent
from apps.platform.services.audit import record_audit_event, verify_audit_chain
from apps.platform.services.rls import SYSTEM_CONTEXT, ActorContext, actor_context_for_user, rls_transaction
from tests.conftest import AUDIT_TRUNCATE_TRIGGER, grant, sign_in

pytestmark = [pytest.mark.production_database, pytest.mark.django_db]

PROBE_ROLE = "benems_rls_probe"
PASSWORD = "correct horse battery staple 42"  # noqa: S105 (test-only value)


@pytest.fixture(autouse=True)
def _production_database_only() -> None:
    if connection.vendor != "postgresql":
        pytest.skip("Needs the production database engine")


@pytest.fixture
def probe_role(db: None) -> str:
    """A role without BYPASSRLS, the way the application connects in production.

    CREATE ROLE is transactional, so the test's rollback removes it again.
    """
    with connection.cursor() as cursor:
        cursor.execute("CREATE ROLE benems_rls_probe NOLOGIN NOSUPERUSER NOBYPASSRLS")
        cursor.execute("GRANT USAGE ON SCHEMA public TO benems_rls_probe")
        cursor.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO benems_rls_probe")
    return PROBE_ROLE


@contextmanager
def as_probe(ctx: ActorContext | None) -> Iterator[None]:
    """Run as the probe role inside one transaction, with ``ctx`` as the RLS actor (None: no actor)."""
    with ExitStack() as stack:
        stack.enter_context(rls_transaction(ctx) if ctx is not None else transaction.atomic())
        cursor = stack.enter_context(connection.cursor())
        cursor.execute("SET LOCAL ROLE benems_rls_probe")
        yield
        cursor.execute("RESET ROLE")


def _session(user: AppUser) -> UserSession:
    with rls_transaction(SYSTEM_CONTEXT):
        now = timezone.now()
        return UserSession.objects.create(
            user=user,
            session_key_hash=uuid.uuid4().hex * 2,
            authorization_revision=1,
            absolute_expires_at=now + timedelta(hours=1),
        )


def test_sessions_are_visible_only_to_their_owner(probe_role: str) -> None:
    alice = AppUser.objects.create_user("alice@example.invalid")
    bob = AppUser.objects.create_user("bob@example.invalid")
    _session(alice)
    bob_session = _session(bob)
    alice_ctx = actor_context_for_user(alice)
    with as_probe(alice_ctx):
        assert set(UserSession.objects.values_list("user_id", flat=True)) == {alice.pk}
        assert UserSession.objects.filter(pk=bob_session.pk).update(revoked_reason="x") == 0
    with as_probe(None):
        assert UserSession.objects.count() == 0
    with as_probe(SYSTEM_CONTEXT):
        assert UserSession.objects.count() == 2


def test_users_can_update_only_their_own_row(probe_role: str) -> None:
    alice = AppUser.objects.create_user("alice@example.invalid")
    bob = AppUser.objects.create_user("bob@example.invalid")
    with as_probe(actor_context_for_user(alice)):
        assert AppUser.objects.filter(pk=alice.pk).update(display_name="Alice") == 1
        assert AppUser.objects.filter(pk=bob.pk).update(display_name="Mallory") == 0
    with as_probe(None):
        assert AppUser.objects.filter(pk=alice.pk).update(display_name="Anon") == 0


def test_grants_and_invitations_are_hidden_from_actors(probe_role: str) -> None:
    alice = AppUser.objects.create_user("alice@example.invalid")
    bob = AppUser.objects.create_user("bob@example.invalid")
    with rls_transaction(SYSTEM_CONTEXT):
        RoleGrant.objects.create(user=alice, role=Role.RECORDS_STEWARD.value, scope_type=ScopeType.ORGANIZATION.value)
        RoleGrant.objects.create(user=bob, role=Role.SYSTEM_ADMIN.value, scope_type=ScopeType.ORGANIZATION.value)
        Invitation.objects.create(
            email="x@example.invalid",
            token_digest=token_digest("t"),
            intended_role=Role.GRADUATE.value,
            scope_type=ScopeType.SCHOOL.value,
            scope_ref="Alliance High",
            expires_at=timezone.now() + timedelta(hours=1),
        )
    with as_probe(actor_context_for_user(alice)):
        assert list(RoleGrant.objects.values_list("user_id", flat=True)) == [alice.pk]
        assert Invitation.objects.count() == 0
        with pytest.raises(DatabaseError), transaction.atomic():
            RoleGrant.objects.create(user=alice, role=Role.SYSTEM_ADMIN.value, scope_type=ScopeType.ORGANIZATION.value)


def test_access_requests_are_visible_only_to_their_requester(probe_role: str) -> None:
    alice = AppUser.objects.create_user("alice@example.invalid")
    bob = AppUser.objects.create_user("bob@example.invalid")
    with rls_transaction(SYSTEM_CONTEXT):
        for user in (alice, bob):
            AccessRequest.objects.create(requester=user, kind="access", reason="x" * 10, path="/events/1")
    with as_probe(actor_context_for_user(alice)):
        assert list(AccessRequest.objects.values_list("requester_id", flat=True)) == [alice.pk]
        assert AccessRequest.objects.update(status="resolved", decided_by=bob, decided_at=timezone.now()) == 0
        with pytest.raises(DatabaseError), transaction.atomic():
            AccessRequest.objects.create(requester=alice, kind="renewal", reason="x" * 10, path="/events/2")
    with as_probe(None):
        assert AccessRequest.objects.count() == 0


def test_a_retreat_always_hangs_under_an_event() -> None:
    with rls_transaction(SYSTEM_CONTEXT):
        school = ScopeNode.objects.create(kind=ScopeType.SCHOOL.value, name="Alliance High")
        for parent_kind in (None, ScopeType.EVENT.value):
            with pytest.raises(IntegrityError), transaction.atomic():
                ScopeNode.objects.create(
                    kind=ScopeType.RETREAT_SESSION.value, name="Under a school", parent=school, parent_kind=parent_kind
                )


def test_actor_cannot_write_audit_events(probe_role: str) -> None:
    alice = AppUser.objects.create_user("alice@example.invalid")
    with as_probe(actor_context_for_user(alice)), pytest.raises(DatabaseError), transaction.atomic():
        AuditEvent.objects.create(
            action="forged", resource_type="x", outcome="success", prev_hash="f" * 64, event_hash="e" * 64
        )


def test_app_actor_id_is_null_safe_after_reset_and_outside_a_transaction() -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT set_config('app.actor_id', '', false)")
        cursor.execute("SELECT app_actor_id(), app_is_system()")
        assert cursor.fetchone() == (None, False)
        cursor.execute("RESET app.actor_id")
        cursor.execute("SELECT app_actor_id()")
        assert cursor.fetchone() == (None,)
    actor = uuid.uuid4()
    with rls_transaction(ActorContext(actor, "", "ORGANIZATION", "")), connection.cursor() as cursor:
        cursor.execute("SELECT app_actor_id()")
        assert cursor.fetchone() == (actor,)
    with connection.cursor() as cursor:
        cursor.execute("SELECT app_actor_id(), app_is_system()")
        assert cursor.fetchone() == (None, False)


def test_a_malformed_actor_id_fails_closed() -> None:
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("SELECT set_config('app.actor_id', 'not-a-uuid', true)")
        with pytest.raises(DatabaseError), transaction.atomic():
            cursor.execute("SELECT app_actor_id()")


def test_audit_rows_raise_42501_even_for_a_superuser() -> None:
    event = record_audit_event(action="auth.login", resource_type="user", outcome="success")
    for statement in (
        "UPDATE platform_auditevent SET action = 'tampered' WHERE id = %s",
        "DELETE FROM platform_auditevent WHERE id = %s",
    ):
        with pytest.raises(DatabaseError) as raised, transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(statement, [event.pk])
        assert getattr(raised.value.__cause__, "sqlstate", None) == "42501"
    with rls_transaction(SYSTEM_CONTEXT):
        assert AuditEvent.objects.get(pk=event.pk).action == "auth.login"


@pytest.mark.parametrize(
    "overrides",
    [
        {"role": Role.GRADUATE.value},
        {"role": Role.SCHOOL_REPRESENTATIVE.value},
        {"include_descendants": True, "scope_type": ScopeType.SCHOOL.value, "scope_ref": "A"},
        {"self_approved": True},
        {"valid_until_before_from": True},
    ],
)
def test_role_grant_check_constraints(overrides: dict[str, object]) -> None:
    user = AppUser.objects.create_user("holder@example.invalid")
    fields: dict[str, object] = {
        "user": user,
        "role": Role.RECORDS_STEWARD.value,
        "scope_type": ScopeType.ORGANIZATION.value,
    }
    if overrides.pop("self_approved", False):
        fields["approved_by"] = user
    if overrides.pop("valid_until_before_from", False):
        now = timezone.now()
        fields.update(valid_from=now, valid_until=now - timedelta(seconds=1))
    fields.update(overrides)
    with pytest.raises(IntegrityError), rls_transaction(SYSTEM_CONTEXT), transaction.atomic():
        RoleGrant.objects.create(**fields)


def test_one_pending_recovery_per_account() -> None:
    target = AppUser.objects.create_user("target@example.invalid")
    admin = AppUser.objects.create_user("admin@example.invalid")
    expiry = timezone.now() + timedelta(hours=1)
    with rls_transaction(SYSTEM_CONTEXT):
        MfaRecoveryRequest.objects.create(user=target, requested_by=admin, reason="a", expires_at=expiry)
        with pytest.raises(IntegrityError), transaction.atomic():
            MfaRecoveryRequest.objects.create(user=target, requested_by=admin, reason="b", expires_at=expiry)


def test_email_is_unique_regardless_of_case() -> None:
    AppUser.objects.create_user("case@example.invalid")
    with pytest.raises(IntegrityError), rls_transaction(SYSTEM_CONTEXT), transaction.atomic(), connection.cursor() as c:
        c.execute(
            "INSERT INTO identity_appuser (id, email, password, display_name, member_id, is_active, is_staff,"
            " is_superuser, authorization_revision, requires_passkey, must_enroll_mfa, recovery_pending,"
            " created_at, updated_at) VALUES (%s, 'CASE@example.invalid', '!', '', '', true, false, false, 1,"
            " false, true, false, now(), now())",
            [uuid.uuid4()],
        )


@pytest.mark.security_race
@pytest.mark.django_db(transaction=True)
def test_concurrent_redemptions_create_exactly_one_account() -> None:
    token = "race-" + uuid.uuid4().hex
    inviter = AppUser.objects.create_user("inviter@example.invalid", must_enroll_mfa=False)
    grant(inviter, Role.SYSTEM_ADMIN)
    with rls_transaction(SYSTEM_CONTEXT):
        Invitation.objects.create(
            approved_by=inviter,
            invited_by=inviter,
            email="racer@example.invalid",
            token_digest=token_digest(token),
            intended_role=Role.RECORDS_STEWARD.value,
            scope_type=ScopeType.ORGANIZATION.value,
            expires_at=timezone.now() + timedelta(hours=1),
        )
    barrier = threading.Barrier(4)
    outcomes: list[str] = []
    lock = threading.Lock()

    def redeem() -> None:
        barrier.wait()
        try:
            accept_invitation(token, PASSWORD)
            result = "ok"
        except ValidationError:
            result = "refused"
        except DatabaseError as exc:
            result = f"db:{type(exc).__name__}"
        finally:
            connections.close_all()
        with lock:
            outcomes.append(result)

    threads = [threading.Thread(target=redeem) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert sorted(outcomes) == ["ok", "refused", "refused", "refused"]
    assert AppUser.objects.filter(email="racer@example.invalid").count() == 1


@pytest.mark.security_race
@pytest.mark.django_db(transaction=True)
def test_two_admins_disabling_each_other_leave_one_admin() -> None:
    first = AppUser.objects.create_user("first@example.invalid")
    second = AppUser.objects.create_user("second@example.invalid")
    with rls_transaction(SYSTEM_CONTEXT):
        for admin in (first, second):
            RoleGrant.objects.create(user=admin, role=Role.SYSTEM_ADMIN.value, scope_type=ScopeType.ORGANIZATION.value)
    barrier = threading.Barrier(2)
    outcomes: list[str] = []
    lock = threading.Lock()

    def disable(actor: AppUser, target: AppUser) -> None:
        barrier.wait()
        try:
            disable_user(actor, target.pk, "Race")
            result = "ok"
        except ConflictError:
            result = "refused"
        except Exception as exc:
            result = f"error:{type(exc).__name__}"
        finally:
            connections.close_all()
        with lock:
            outcomes.append(result)

    threads = [
        threading.Thread(target=disable, args=(first, second)),
        threading.Thread(target=disable, args=(second, first)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert sorted(outcomes) == ["ok", "refused"]
    assert AppUser.objects.filter(is_active=True).count() == 1


def test_audit_table_refuses_truncate() -> None:
    record_audit_event(action="a", resource_type="r", outcome="success")
    with connection.cursor() as cursor:
        cursor.execute(f"ALTER TABLE platform_auditevent ENABLE TRIGGER {AUDIT_TRUNCATE_TRIGGER}")
    with pytest.raises(DatabaseError, match="append-only"), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("TRUNCATE platform_auditevent")
    assert AuditEvent.objects.exists()


def _run_together(count: int, work: Callable[[int], str]) -> list[str]:
    barrier = threading.Barrier(count)
    outcomes: list[str] = []
    lock = threading.Lock()

    def run(index: int) -> None:
        barrier.wait()
        try:
            result = work(index)
        except Exception as exc:
            result = f"error:{type(exc).__name__}"
        finally:
            connections.close_all()
        with lock:
            outcomes.append(result)

    threads = [threading.Thread(target=run, args=(index,)) for index in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    return outcomes


@pytest.mark.security_race
@pytest.mark.django_db(transaction=True)
def test_concurrent_audit_appends_keep_one_intact_chain() -> None:
    outcomes = _run_together(
        6, lambda i: str(record_audit_event(action=f"a{i}", resource_type="r", outcome="success").sequence)
    )
    assert sorted(outcomes, key=int) == ["1", "2", "3", "4", "5", "6"]
    assert verify_audit_chain() == (6, None)


@pytest.mark.security_race
@pytest.mark.django_db(transaction=True)
def test_concurrent_retries_of_one_key_run_once_and_replay() -> None:
    admin = AppUser.objects.create_user("admin@example.invalid", must_enroll_mfa=False)
    grant(admin, Role.SYSTEM_ADMIN)
    cookies = sign_in(admin).cookies
    body = {
        "email": "racer@example.invalid",
        "intended_role": "Records steward",
        "scope_type": "ORGANIZATION",
        "reason": "Joining the team",
    }

    def attempt(_: int) -> str:
        client = Client()
        client.cookies = cookies
        response = client.post(
            "/api/v1/invitations", body, content_type="application/json", headers={"Idempotency-Key": "same-key-1"}
        )
        return f"{response.status_code}:{response.get('Idempotent-Replayed', 'first')}"

    outcomes = _run_together(4, attempt)
    assert sorted(outcomes) == ["201:first", "201:true", "201:true", "201:true"]
    assert Invitation.objects.filter(email="racer@example.invalid").count() == 1

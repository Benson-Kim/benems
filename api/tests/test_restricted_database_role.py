"""The API's main flows served over a role that is neither a superuser nor allowed to bypass row-level
security, which is how the application connects in production, and what that role is refused directly."""

from __future__ import annotations

import base64
import pickle
import re
import threading
import time
import uuid
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from allauth.account.models import EmailAddress
from allauth.mfa.models import Authenticator
from allauth.mfa.totp.internal.auth import generate_totp_secret
from django.core.cache import caches
from django.db import DatabaseError, connection, connections, transaction
from django.test import Client, override_settings
from django.utils import timezone
from psycopg import sql

from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser, MfaRecoveryRequest, RoleGrant, UserSession
from apps.identity.services.grants import GrantRequest, disable_user, grant_role, revoke_role_grant
from apps.identity.services.invitations import InvitationRequest, accept_invitation, issue_invitation
from apps.identity.services.recovery import approve_and_complete_mfa_recovery, request_mfa_recovery
from apps.identity.services.restore import record_tombstone
from apps.identity.services.scopes import register_scope, rename_record_scope
from apps.platform import apps as platform_app
from apps.platform.models import RateLimitBucket, RestoreTombstone
from apps.platform.services.audit import verify_audit_chain
from apps.platform.services.crypto import KeyRing, unseal
from apps.platform.services.ratelimit import check_rate_limit
from apps.platform.services.rls import SYSTEM_CONTEXT, actor_context_for_user, rls_transaction
from apps.platform.services.shared_cache import UnreadableCacheValueError
from tests.conftest import (
    GOOD_PASSWORD,
    add_authenticator,
    app_code,
    as_probe,
    grant,
    post,
    record_mfa,
    sign_in,
)
from tests.test_identity_api import INVITE

pytestmark = [pytest.mark.production_database, pytest.mark.django_db]
MakeUser = Callable[..., AppUser]
SHARED_CACHE = {"default": {"BACKEND": "apps.platform.services.shared_cache.SharedCache", "LOCATION": "platform_cache"}}
CLOSED_TO_ACTORS = (
    "platform_auditevent",
    "platform_cache",
    "platform_outboxmessage",
    "platform_ratelimitbucket",
    "platform_restoretombstone",
    "django_session",
    "identity_invitation",
    "identity_scopenode",
    "account_emailconfirmation",
)
# The framework's own bookkeeping, which holds nothing about people or access.
WITHOUT_POLICIES = {
    "auth_group",
    "auth_group_permissions",
    "auth_permission",
    "django_content_type",
    "django_migrations",
}


@pytest.fixture(autouse=True)
def _production_database_only() -> None:
    if connection.vendor != "postgresql":
        pytest.skip("Needs the production database engine")


def _json(client: Client, method: str, path: str, body: object | None = None) -> Any:
    return getattr(client, method)(path, body or {}, content_type="application/json")


@pytest.fixture
def enrolled(make_user: MakeUser) -> tuple[AppUser, str]:
    user, secret = make_user(), generate_totp_secret()
    with rls_transaction(SYSTEM_CONTEXT):
        user.set_password(GOOD_PASSWORD)
        user.save()
        EmailAddress.objects.create(user=user, email=user.email, verified=True, primary=True)
    add_authenticator(user, Authenticator.Type.TOTP, secret)
    return user, secret


def _login(client: Client, user: AppUser, secret: str) -> None:
    response = _json(client, "post", "/api/v1/auth/login", {"email": user.email, "password": GOOD_PASSWORD})
    assert response.status_code == 401
    response = _json(client, "post", "/api/v1/auth/2fa/authenticate", {"code": app_code(secret)})
    assert response.status_code == 200, response.content


@override_settings(CACHES=SHARED_CACHE)
def test_a_person_can_sign_in_step_up_and_sign_out(
    enrolled: tuple[AppUser, str], served_as_probe: Callable[[], None]
) -> None:
    user, secret = enrolled
    served_as_probe()
    client = Client()
    assert client.get("/health/ready").json() == {"status": "ok", "checks": {"database": "ok", "cache": "ok"}}
    _login(client, user, secret)
    assert client.get("/api/v1/me").json()["email"] == user.email
    assert len(client.get("/api/v1/sessions").json()["items"]) == 1
    assert len(client.get("/api/v1/account/authenticators").json()["data"]) == 1
    confirmed = _json(client, "post", "/api/v1/auth/2fa/reauthenticate", {"code": app_code(secret)})
    assert confirmed.status_code == 200
    assert _json(client, "post", "/api/v1/auth/step-up").status_code == 200
    assert _json(client, "delete", "/api/v1/account/authenticators/totp").status_code == 409
    changed = _json(
        client,
        "post",
        "/api/v1/account/password/change",
        {"current_password": GOOD_PASSWORD, "new_password": GOOD_PASSWORD + " new"},
    )
    assert changed.status_code == 200, changed.content
    asked = {"kind": "access", "reason": "I need the event rota", "path": "/events", "refusal": ""}
    assert post(client, "/api/v1/access-requests", asked).status_code == 201
    assert post(client, "/api/v1/access-requests", asked).status_code == 409
    assert len(client.get("/api/v1/me/access-requests").json()["items"]) == 1
    assert _json(client, "delete", "/api/v1/auth/session").status_code == 401
    assert client.get("/api/v1/me").status_code == 401


def test_a_new_person_can_accept_enrol_and_reset_a_password(
    make_user: MakeUser, served_as_probe: Callable[[], None], django_capture_on_commit_callbacks: Any, mailoutbox: Any
) -> None:
    admin = sign_in(make_user(Role.SYSTEM_ADMIN))
    served_as_probe()
    assert post(admin, "/api/v1/invitations", INVITE).status_code == 201
    with rls_transaction(SYSTEM_CONTEXT), connection.cursor() as cursor:
        cursor.execute("SELECT payload ->> 'sealed_token' FROM platform_outboxmessage")
        token = unseal(cursor.fetchone()[0], KeyRing.OUTBOX)
    client = Client()
    accepted = _json(client, "post", "/api/v1/invitations/accept", {"token": token, "password": GOOD_PASSWORD})
    assert accepted.status_code == 201, accepted.content
    signed_in = _json(client, "post", "/api/v1/auth/login", {"email": INVITE["email"], "password": GOOD_PASSWORD})
    assert signed_in.status_code == 200, signed_in.content
    assert _json(client, "post", "/api/v1/auth/reauthenticate", {"password": GOOD_PASSWORD}).status_code == 200
    shown = client.get("/api/v1/account/authenticators/totp").json()["meta"]["secret"]
    with django_capture_on_commit_callbacks(execute=True):
        added = _json(client, "post", "/api/v1/account/authenticators/totp", {"code": app_code(shown)})
        assert added.status_code == 200, added.content
    assert client.get("/api/v1/sessions").status_code == 200
    with django_capture_on_commit_callbacks(execute=True):
        asked = _json(Client(), "post", "/api/v1/auth/password/request", {"email": INVITE["email"]})
    assert asked.status_code == 200
    key = str(mailoutbox[-1].body).split("key=")[1].split()[0]
    reset = _json(Client(), "post", "/api/v1/auth/password/reset", {"key": key, "password": GOOD_PASSWORD + " 2"})
    assert reset.status_code == 401, reset.content
    assert client.get("/api/v1/me").status_code == 401


def test_administrators_can_manage_access(make_user: MakeUser, served_as_probe: Callable[[], None]) -> None:
    admin, second = sign_in(make_user(Role.SYSTEM_ADMIN)), sign_in(make_user(Role.SYSTEM_ADMIN))
    target = make_user()
    served_as_probe()
    scope = post(admin, "/api/v1/scopes", {"kind": "EVENT", "name": "Nakuru 2027"})
    assert scope.status_code == 201, scope.content
    created = post(
        admin,
        "/api/v1/grants",
        {
            "user_id": str(target.pk),
            "role": "Event coordinator",
            "scope_type": "EVENT",
            "scope_id": scope.json()["id"],
            "reason": "Coordinating",
        },
    )
    assert created.status_code == 201, created.content
    revoked = post(admin, f"/api/v1/grants/{created.json()['id']}/revoke", {"reason": "Moved"})
    assert revoked.status_code == 200, revoked.content
    opened = post(admin, "/api/v1/mfa-recovery", {"user_id": str(target.pk), "reason": "Lost phone"})
    assert opened.status_code == 201, opened.content
    approved = post(second, f"/api/v1/mfa-recovery/{opened.json()['id']}/approve")
    assert approved.status_code == 200, approved.content
    for path in ("grants", "invitations", "scopes", "mfa-recovery", "access-requests"):
        assert admin.get(f"/api/v1/{path}").status_code == 200, path
    assert verify_audit_chain()[1] is None


def test_every_table_with_personal_or_access_data_forces_row_security() -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT relname FROM pg_class WHERE relkind = 'r' AND relnamespace = 'public'::regnamespace"
            " AND NOT (relrowsecurity AND relforcerowsecurity)"
        )
        assert {row[0] for row in cursor.fetchall()} == WITHOUT_POLICIES


@pytest.mark.parametrize("table", CLOSED_TO_ACTORS)
def test_an_actor_sees_nothing_in_system_tables(probe_role: str, make_user: MakeUser, table: str) -> None:
    admin, user = make_user(Role.SYSTEM_ADMIN), make_user()
    post(sign_in(admin), "/api/v1/invitations", INVITE)
    with as_probe(actor_context_for_user(user)), connection.cursor() as cursor:
        cursor.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table)))
        assert cursor.fetchone()[0] == 0


def test_an_actor_sees_only_their_own_account_rows(probe_role: str, make_user: MakeUser) -> None:
    mine, other = make_user(), make_user()
    for user in (mine, other):
        add_authenticator(user, Authenticator.Type.WEBAUTHN)
        with rls_transaction(SYSTEM_CONTEXT):
            EmailAddress.objects.create(user=user, email=user.email, verified=True, primary=True)
    with as_probe(None):
        assert not AppUser.objects.exists()
    with as_probe(actor_context_for_user(mine)):
        assert list(AppUser.objects.all()) == [mine]
        assert set(Authenticator.objects.values_list("user_id", flat=True)) == {mine.pk}
        assert set(EmailAddress.objects.values_list("user_id", flat=True)) == {mine.pk}
        assert Authenticator.objects.filter(user=mine).delete()[0] == 0
        assert EmailAddress.objects.filter(user=mine).update(email="x@example.invalid") == 0


@pytest.mark.parametrize(
    "change",
    [
        {"is_superuser": True},
        {"is_staff": True},
        {"is_active": False},
        {"deactivated_at": timezone.now()},
        {"authorization_revision": 9},
        {"must_enroll_mfa": True},
        {"mfa_enrolled_at": timezone.now()},
        {"requires_passkey": True},
        {"recovery_pending": True},
        {"email": "taken@example.invalid"},
        {"member_id": "KH-0001"},
    ],
)
def test_an_actor_cannot_change_what_their_account_may_do(
    probe_role: str, make_user: MakeUser, change: dict[str, Any]
) -> None:
    user = make_user()
    with as_probe(actor_context_for_user(user)):
        with pytest.raises(DatabaseError, match="only the system"), transaction.atomic():
            AppUser.objects.filter(pk=user.pk).update(**change)
        assert AppUser.objects.filter(pk=user.pk).update(display_name="Renamed") == 1


def test_helper_functions_ignore_the_callers_search_path() -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT proname FROM pg_proc p WHERE pronamespace = 'public'::regnamespace"
            " AND NOT COALESCE(array_to_string(proconfig, ',') LIKE '%%search_path=pg_catalog%%', false)"
            # An extension's own compiled functions never look a name up.
            " AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = p.oid AND d.deptype = 'e')"
        )
        assert cursor.fetchall() == []


@override_settings(CACHES=SHARED_CACHE)
def test_the_shared_cache_works_and_stays_closed(served_as_probe: Callable[[], None]) -> None:
    served_as_probe()
    cache = caches["default"]
    cache.set("a", {"n": 1}, 60)
    assert cache.get("a") == {"n": 1}
    assert cache.has_key("a")
    assert cache.add("a", 2) is False
    with connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM platform_cache")
        assert cursor.fetchone()[0] == 0
    cache.delete("a")
    assert cache.get("a") is None
    cache.clear()


@override_settings(CACHES=SHARED_CACHE, ACCOUNT_RATE_LIMITS={"reset_password": "2/d/ip"})
def test_a_network_is_limited_without_its_address_being_kept(served_as_probe: Callable[[], None]) -> None:
    served_as_probe()
    client = Client(REMOTE_ADDR="203.0.113.77")
    path = "/api/v1/auth/password/request"
    answers = [_json(client, "post", path, {"email": f"nobody{n}@example.invalid"}).status_code for n in range(3)]
    assert answers == [200, 200, 429]
    assert _json(Client(REMOTE_ADDR="203.0.113.78"), "post", path, {"email": INVITE["email"]}).status_code == 200
    with rls_transaction(SYSTEM_CONTEXT), connection.cursor() as cursor:
        cursor.execute("SELECT cache_key FROM platform_cache")
        keys = [key for (key,) in cursor.fetchall()]
    assert keys
    assert all(re.fullmatch("[0-9a-f]{64}", key) for key in keys)


@override_settings(CACHES=SHARED_CACHE)
def test_the_shared_cache_follows_its_time_limits(served_as_probe: Callable[[], None]) -> None:
    served_as_probe()
    cache = caches["default"]
    cache.set_many({"kept": [1.5, 2.5], "over": "x"}, None)
    cache.set("over", "x", -1)
    assert cache.get_many(["kept", "over", "absent"]) == {"kept": [1.5, 2.5]}
    assert (cache.touch("absent"), cache.touch("kept", 60)) == (False, True)
    cache.set("over", "x", -1)
    assert cache.add("over", "y", 60) is True
    assert (cache.add("over", "z", 60), cache.get("over")) == (False, "y")
    cache.clear()


@override_settings(CACHES=SHARED_CACHE)
def test_the_shared_cache_never_runs_what_it_stores(
    served_as_probe: Callable[[], None], monkeypatch: pytest.MonkeyPatch
) -> None:
    pickled = base64.b64encode(pickle.dumps([time.time()])).decode()

    def refuse(*_: object, **__: object) -> None:
        raise AssertionError("The cache used a format that can run code.")

    for name in ("load", "loads", "dump", "dumps"):
        monkeypatch.setattr(pickle, name, refuse)
    served_as_probe()
    cache = caches["default"]
    cache.set("limit", [1.5], 60)
    assert cache.get("limit") == [1.5]
    for stored in (pickled, "{", "NaN", ""):
        with rls_transaction(SYSTEM_CONTEXT), connection.cursor() as cursor:
            cursor.execute("UPDATE platform_cache SET value = %s", [stored])
        with pytest.raises(UnreadableCacheValueError):
            cache.get("limit")
        assert cache.add("limit", [], 60) is False


def _tombstone() -> RestoreTombstone:
    return record_tombstone("grant_revoked", uuid.uuid4(), "Moved", now=timezone.now())


@pytest.mark.parametrize(
    "statement",
    [
        "DELETE FROM platform_restoretombstone",
        "UPDATE platform_restoretombstone SET reason = 'Changed'",
        "UPDATE platform_restoretombstone SET target_id = gen_random_uuid(), replayed_at = now()",
    ],
)
def test_the_system_cannot_remove_or_rewrite_a_tombstone(served_as_probe: Callable[[], None], statement: str) -> None:
    served_as_probe()
    kept = _tombstone()
    refused = pytest.raises(DatabaseError, match="platform_restoretombstone is append-only")
    with refused as caught, rls_transaction(SYSTEM_CONTEXT), connection.cursor() as cursor:
        cursor.execute(statement)
    assert getattr(caught.value.__cause__, "sqlstate", None) == "42501"
    with rls_transaction(SYSTEM_CONTEXT):
        kept.replayed_at = timezone.now()
        kept.save(update_fields=["replayed_at"])
        assert RestoreTombstone.objects.get(replayed_at__isnull=False) == kept


def test_tombstones_refuse_truncate() -> None:
    kept = _tombstone()
    with connection.cursor() as cursor:
        cursor.execute("ALTER TABLE platform_restoretombstone ENABLE TRIGGER platform_restoretombstone_no_truncate")
    with pytest.raises(DatabaseError, match="append-only"), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("TRUNCATE platform_restoretombstone")
    assert RestoreTombstone.objects.get() == kept


@pytest.mark.django_db(transaction=True)
def test_a_transaction_the_framework_did_not_open_is_closed(caplog: pytest.LogCaptureFixture) -> None:
    connection.ensure_connection()
    platform_app.ensure_no_open_transaction(sender=None)
    assert connection.connection is not None
    connection.connection.execute("BEGIN")
    platform_app.ensure_no_open_transaction(sender=None)
    assert connection.connection is None
    connection.set_autocommit(False)
    platform_app.ensure_no_open_transaction(sender=None)
    assert connection.connection is None
    assert sum("open transaction" in message for message in caplog.messages) == 2
    connection.connect()


@pytest.mark.django_db(transaction=True)
def test_a_system_block_takes_one_statement_to_set_up(django_assert_num_queries: Any) -> None:
    with django_assert_num_queries(4), rls_transaction(SYSTEM_CONTEXT):  # begin, settings, query, commit
        RateLimitBucket.objects.exists()
    with connection.cursor() as cursor:
        cursor.execute("SELECT COALESCE(current_setting('app.is_system', true), '')")
        assert cursor.fetchone()[0] == ""


def test_a_nested_block_restores_the_callers_settings(make_user: MakeUser) -> None:
    ctx = actor_context_for_user(make_user())
    assert ctx is not None

    def current() -> tuple[str, str]:
        with connection.cursor() as cursor:
            cursor.execute("SELECT current_setting('app.actor_id'), current_setting('app.is_system')")
            row: tuple[str, str] = cursor.fetchone()
            return row

    with rls_transaction(ctx):
        with rls_transaction(SYSTEM_CONTEXT):
            assert current() == ("", "on")
        assert current() == (str(ctx.actor_id), "off")


def _race(*jobs: Callable[[], object]) -> list[str]:
    barrier, outcomes = threading.Barrier(len(jobs)), [""] * len(jobs)

    def run(index: int) -> None:
        barrier.wait()
        try:
            jobs[index]()
            outcomes[index] = "ok"
        except DatabaseError as exc:
            outcomes[index] = f"database: {exc}"
        except Exception as exc:
            outcomes[index] = type(exc).__name__
        finally:
            connections.close_all()

    threads = [threading.Thread(target=run, args=(index,)) for index in range(len(jobs))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    return outcomes


@pytest.mark.security_race
@pytest.mark.django_db(transaction=True)
def test_crossed_administrator_actions_never_deadlock(make_user: MakeUser) -> None:
    for _ in range(5):
        first, second, spare = (make_user(Role.SYSTEM_ADMIN) for _ in range(3))
        target = make_user()
        held = grant(second, Role.RECORDS_STEWARD)
        opened = request_mfa_recovery(spare, target.pk, "Lost phone")
        client = sign_in(target)
        outcomes = _race(
            lambda first=first, held=held: revoke_role_grant(first, held.pk, "Moved"),  # type: ignore[misc]
            lambda first=first, second=second: disable_user(second, first.pk, "Left"),  # type: ignore[misc]
            lambda first=first, opened=opened: approve_and_complete_mfa_recovery(first, opened.pk),  # type: ignore[misc]
            lambda second=second, target=target: grant_role(  # type: ignore[misc]
                second,
                GrantRequest(
                    user_id=target.pk,
                    role=Role.RECORDS_STEWARD,
                    scope_type=ScopeType.ORGANIZATION,
                    reason="Helping",
                ),
            ),
            lambda client=client: post(client, "/api/v1/sessions/revoke-others"),  # type: ignore[misc]
        )
        assert not [outcome for outcome in outcomes if outcome.startswith("database")], outcomes
    assert verify_audit_chain()[1] is None


@pytest.mark.security_race
@pytest.mark.django_db(transaction=True)
def test_access_given_while_a_scope_is_renamed_carries_its_new_name(make_user: MakeUser) -> None:
    admin = make_user(Role.SYSTEM_ADMIN)
    for attempt in range(5):
        node = register_scope(admin, ScopeType.SCHOOL, f"School {attempt}")
        access: dict[str, Any] = {"scope_type": ScopeType.SCHOOL, "scope_id": node.pk, "reason": "Joining"}
        invited = issue_invitation(
            admin,
            InvitationRequest(email=f"teacher{attempt}@example.org", intended_role=Role.RECORDS_STEWARD, **access),
        )
        request = GrantRequest(user_id=make_user().pk, role=Role.RECORDS_STEWARD, **access)
        outcomes = _race(
            lambda node=node, attempt=attempt: rename_record_scope(node.pk, f"Renamed {attempt}"),  # type: ignore[misc]
            lambda invited=invited: accept_invitation(invited.token, GOOD_PASSWORD),  # type: ignore[misc]
            lambda request=request: grant_role(admin, request),  # type: ignore[misc]
        )
        assert outcomes == ["ok"] * 3
        names = RoleGrant.objects.filter(scope_id=node.pk).values_list("scope_ref", flat=True)
        assert list(names) == [f"Renamed {attempt}"] * 2


@pytest.mark.security_race
@pytest.mark.django_db(transaction=True)
def test_access_given_by_name_while_that_scope_is_registered_is_linked(make_user: MakeUser) -> None:
    admin, other = make_user(Role.SYSTEM_ADMIN), make_user(Role.SYSTEM_ADMIN)
    for attempt in range(5):
        access: dict[str, Any] = {"scope_type": ScopeType.SCHOOL, "scope_ref": f"School {attempt}", "reason": "New"}
        invited = issue_invitation(
            admin, InvitationRequest(email=f"head{attempt}@example.org", intended_role=Role.RECORDS_STEWARD, **access)
        )
        request = GrantRequest(user_id=make_user().pk, role=Role.RECORDS_STEWARD, **access)
        outcomes = _race(
            lambda attempt=attempt: register_scope(other, ScopeType.SCHOOL, f"SCHOOL {attempt}"),  # type: ignore[misc]
            lambda invited=invited: accept_invitation(invited.token, GOOD_PASSWORD),  # type: ignore[misc]
            lambda request=request: grant_role(admin, request),  # type: ignore[misc]
        )
        assert outcomes == ["ok"] * 3
    school = RoleGrant.objects.filter(scope_type=ScopeType.SCHOOL)
    assert (school.count(), school.filter(scope_id__isnull=True).count()) == (10, 0)


@pytest.mark.security_race
@pytest.mark.django_db(transaction=True)
def test_a_session_disabled_while_its_request_waits_does_not_write(make_user: MakeUser) -> None:
    admin, leaver, target = make_user(Role.SYSTEM_ADMIN), make_user(Role.SYSTEM_ADMIN), make_user()
    client = sign_in(leaver)
    locked, release = threading.Event(), threading.Event()

    def disable() -> None:
        try:
            with transaction.atomic():
                disable_user(admin, leaver.pk, "Left")
                locked.set()
                release.wait(10)
        finally:
            connections.close_all()

    results: list[int] = []

    def recover() -> None:
        try:
            body = {"user_id": str(target.pk), "reason": "Lost phone"}
            results.append(post(client, "/api/v1/mfa-recovery", body).status_code)
        finally:
            connections.close_all()

    first, second = threading.Thread(target=disable), threading.Thread(target=recover)
    first.start()
    assert locked.wait(10)
    second.start()
    second.join(1)
    release.set()
    first.join(15)
    second.join(15)
    assert results == [401]
    assert not MfaRecoveryRequest.objects.exists()


@pytest.mark.security_race
@pytest.mark.django_db(transaction=True)
def test_two_requests_cannot_each_remove_the_others_last_passkey(make_user: MakeUser) -> None:
    user = make_user()
    keys = [add_authenticator(user, Authenticator.Type.WEBAUTHN) for _ in range(2)]
    clients = [sign_in(user) for _ in keys]
    for client in clients:
        record_mfa(client, user, type="webauthn")
    path = "/api/v1/account/authenticators/webauthn"
    codes: list[int] = []

    def remove(client: Client, key: Authenticator) -> None:
        codes.append(_json(client, "delete", path, {"authenticators": [key.pk]}).status_code)

    _race(*(lambda c=c, k=k: remove(c, k) for c, k in zip(clients, keys, strict=True)))
    assert sorted(codes) == [200, 409]
    assert Authenticator.objects.filter(user=user).count() == 1


@pytest.mark.security_race
@pytest.mark.django_db(transaction=True)
def test_concurrent_hits_never_exceed_the_limit() -> None:
    allowed: list[bool] = []
    _race(*(lambda: allowed.append(check_rate_limit("shared", 3, 60)) for _ in range(6)))
    assert sum(allowed) == 3
    bucket = RateLimitBucket.objects.get()
    assert bucket.count == 3


def test_a_stale_session_record_is_not_revived(make_user: MakeUser) -> None:
    client = sign_in(make_user())
    now = timezone.now()
    UserSession.objects.update(created_at=now - timedelta(days=1), absolute_expires_at=now - timedelta(seconds=1))
    assert client.get("/api/v1/me").status_code == 401
    assert client.get("/api/v1/me").status_code == 401

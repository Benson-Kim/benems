from __future__ import annotations

import itertools
import os
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, ExitStack, contextmanager
from pathlib import Path
from typing import Any

import pytest
from allauth.mfa.models import Authenticator
from allauth.mfa.totp.internal.auth import format_hotp_value, hotp_value, yield_hotp_counters_from_time
from django.core.cache import cache
from django.db import connection, transaction
from django.test import Client
from django.urls import get_resolver
from django.utils import timezone

from apps.education.services.files import set_transcript_files
from apps.filestore.storage import reset_object_storage
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser, RoleGrant, ScopeNode, UserSession
from apps.platform.db.append_only import NO_TRUNCATE_SUFFIX
from apps.platform.http.health import readiness
from apps.platform.services.crypto import KeyRing, seal
from apps.platform.services.rls import SYSTEM_CONTEXT, ActorContext, actor_context_for_user, rls_transaction
from tests.stored_files import InMemoryFiles

_counter = itertools.count(1)
BACKEND = "apps.identity.accounts.AccountBackend"
AUDIT_TRUNCATE_TRIGGER = "platform_auditevent_no_truncate"
# Roles belong to the whole database server, so test runs side by side each need their own.
PROBE_ROLE = f"benems_rls_probe_{os.getpid()}"
GOOD_PASSWORD = "correct horse battery staple 42"  # noqa: S105 (test-only value)


def grant(user: AppUser, role: Role, scope_type: ScopeType = ScopeType.ORGANIZATION, **extra: Any) -> RoleGrant:
    with rls_transaction(SYSTEM_CONTEXT):
        return RoleGrant.objects.create(user=user, role=role.value, scope_type=scope_type.value, **extra)


def change_account(user: AppUser, **fields: Any) -> None:
    """Put an account in a state that only the server's own code may give it."""
    with rls_transaction(SYSTEM_CONTEXT):
        AppUser.objects.filter(pk=user.pk).update(**fields)
    for name, value in fields.items():
        setattr(user, name, value)


def register_scope(kind: ScopeType, name: str, parent: ScopeNode | None = None) -> ScopeNode:
    with rls_transaction(SYSTEM_CONTEXT):
        return ScopeNode.register(kind, name, parent=parent, created_by=None, now=timezone.now())


@pytest.fixture(autouse=True)
def fresh_readiness() -> None:
    readiness.forget()


@pytest.fixture(autouse=True)
def private_files(settings: Any, tmp_path: Path) -> Iterator[Path]:
    """Every test stores files in a folder of its own."""
    settings.FILE_STORAGE_LOCAL_ROOT = tmp_path / "files"
    reset_object_storage()
    yield tmp_path / "files"
    reset_object_storage()


@pytest.fixture
def stored_files() -> Iterator[InMemoryFiles]:
    files = InMemoryFiles()
    previous = set_transcript_files(files)
    yield files
    set_transcript_files(previous)


@pytest.fixture
def make_user() -> Callable[..., AppUser]:
    def build(*roles: Role, email: str = "") -> AppUser:
        user = AppUser.objects.create_user(email or f"user{next(_counter)}@example.invalid", must_enroll_mfa=False)
        for role in roles:
            grant(user, role)
        return user

    return build


def sign_in(user: AppUser, *, step_up: bool = True, csrf: bool = False) -> Client:
    """A client with a bound server-side session; step_up marks it MFA-verified just now."""
    client = Client(enforce_csrf_checks=csrf)
    client.force_login(user, backend=BACKEND)
    assert client.get("/api/v1/me").status_code == 200
    if step_up:
        UserSession.objects.filter(user=user).update(mfa_verified_at=timezone.now())
    return client


def record_mfa(client: Client, user: AppUser, *, seconds_ago: float = 0, **changes: object) -> None:
    """The session record that confirming with an authenticator leaves behind."""
    session = client.session
    record = {"method": "mfa", "at": time.time() - seconds_ago, "type": "totp", "reauthenticated": True} | changes
    session["account_authentication_methods"] = [record]
    session["account_authentication_methods_user"] = str(user.pk)
    session.save()


def post(client: Client, path: str, body: object | None = None, *, key: str | None = None) -> Any:
    headers = {"Idempotency-Key": key or uuid.uuid4().hex}
    return client.post(path, body if body is not None else {}, content_type="application/json", headers=headers)


@pytest.fixture(scope="session")
def django_db_setup(django_db_setup: None, django_db_blocker: Any) -> None:
    """Transactional tests empty the tables with TRUNCATE between tests, which append-only tables refuse.
    Every no-truncate trigger is switched off for the test database; a test that checks one switches it
    back on inside its own transaction."""
    with django_db_blocker.unblock():
        allow_emptying_tables()
    # Loading the routes inside a test's transaction can outlast the database's limit on idle transactions.
    _ = get_resolver().url_patterns


def allow_emptying_tables() -> None:
    """A test that rebuilds tables calls this again, because a new trigger starts switched on."""
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        for table, trigger in no_truncate_triggers(cursor):
            cursor.execute(f'ALTER TABLE "{table}" DISABLE TRIGGER "{trigger}"')


def no_truncate_triggers(cursor: Any) -> list[tuple[str, str]]:
    cursor.execute(
        """
        SELECT c.relname, t.tgname FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid
        WHERE NOT t.tgisinternal AND t.tgname LIKE %s ORDER BY c.relname, t.tgname
        """,
        ["%" + NO_TRUNCATE_SUFFIX.replace("_", r"\_")],
    )
    return list(cursor.fetchall())


@pytest.fixture
def probe_role(db: None) -> str:
    """A role without BYPASSRLS, the way the application connects in production.

    CREATE ROLE is transactional, so the test's rollback removes it again.
    """
    with connection.cursor() as cursor:
        cursor.execute(f"CREATE ROLE {PROBE_ROLE} NOLOGIN NOSUPERUSER NOBYPASSRLS")
        cursor.execute(f"GRANT USAGE ON SCHEMA public TO {PROBE_ROLE}")
        cursor.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {PROBE_ROLE}")
        cursor.execute(f"GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO {PROBE_ROLE}")
        # A deployment grants these when it migrates, because its role exists by then.
        cursor.execute(f"GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA public TO {PROBE_ROLE}")
    return PROBE_ROLE


@pytest.fixture
def served_as_probe(probe_role: str) -> Callable[[], None]:
    """Call it once the data is in place: from then until the test ends, every query runs as the probe role."""

    def switch() -> None:
        with connection.cursor() as cursor:
            cursor.execute(f"SET LOCAL ROLE {PROBE_ROLE}")

    return switch


def app_code(secret: str) -> str:
    """The code an authenticator app shows now. Each code works once, so the record of used ones is cleared."""
    cache.clear()
    return format_hotp_value(hotp_value(secret, next(iter(yield_hotp_counters_from_time()))))


def add_authenticator(user: AppUser, kind: str, secret: str = "") -> Authenticator:
    with rls_transaction(SYSTEM_CONTEXT):
        data = {"secret": seal(secret, KeyRing.MFA)} if secret else {"name": "Security key", "credential": {}}
        created: Authenticator = Authenticator.objects.create(user=user, type=kind, data=data)
        return created


@contextmanager
def as_probe(ctx: ActorContext | None) -> Iterator[None]:
    """Run as the probe role inside one transaction, with ``ctx`` as the RLS actor (None: no actor)."""
    with ExitStack() as stack:
        stack.enter_context(rls_transaction(ctx) if ctx is not None else transaction.atomic())
        cursor = stack.enter_context(connection.cursor())
        cursor.execute(f"SET LOCAL ROLE {PROBE_ROLE}")
        yield
        cursor.execute("RESET ROLE")


@pytest.fixture
def acting(request: pytest.FixtureRequest, db: None) -> Callable[[AppUser], AbstractContextManager[None]]:
    """Run a service call as a person: with row-level security in force where the database has it."""
    if connection.vendor == "postgresql":
        request.getfixturevalue("probe_role")
        return lambda user: as_probe(actor_context_for_user(user))

    def plain(user: AppUser) -> AbstractContextManager[None]:
        context = actor_context_for_user(user)
        assert context is not None
        return rls_transaction(context)

    return plain


@pytest.fixture
def production_database(db: None) -> None:
    if connection.vendor != "postgresql":
        pytest.skip("Needs the production database engine")


@pytest.fixture
def application_role(request: pytest.FixtureRequest, db: None) -> None:
    """Run the whole test as a role that row-level security applies to, so a query a policy would refuse in
    production fails here too. Other databases have no such role and run the test as they are."""
    if connection.vendor != "postgresql":
        return
    request.getfixturevalue("probe_role")
    with connection.cursor() as cursor:
        cursor.execute(f"GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO {PROBE_ROLE}")
        cursor.execute(f"SET LOCAL ROLE {PROBE_ROLE}")

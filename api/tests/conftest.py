from __future__ import annotations

import importlib
import itertools
import os
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from allauth.mfa.models import Authenticator
from allauth.mfa.totp.internal.auth import format_hotp_value, hotp_value, yield_hotp_counters_from_time
from django.core.cache import cache
from django.db import connection, transaction
from django.test import Client
from django.utils import timezone

from apps.education.services.files import set_transcript_files
from apps.filestore.storage import reset_object_storage
from apps.identity.domain.roles import TIME_BOXED_ROLES, Role, SafeguardingClearance, ScopeType
from apps.identity.models import AppUser, RoleGrant, SafeguardingAppointmentApproval, ScopeNode, UserSession
from apps.identity.services.bootstrap import without_an_approver
from apps.identity.services.compartments import only_grant
from apps.identity.services.safeguarding_custody import AppointmentRequest, approve_appointment, propose_appointment
from apps.platform.db.append_only import NO_TRUNCATE_SUFFIX
from apps.platform.domain.errors import CompartmentRequiredError
from apps.platform.http.health import readiness
from apps.platform.services.crypto import KeyRing, seal
from apps.platform.services.rls import (
    SYSTEM_CONTEXT,
    ActorContext,
    actor_context_for_user,
    current_active_grant_id,
    rls_transaction,
)
from tests.parts import Part
from tests.stored_files import InMemoryFiles

_counter = itertools.count(1)
BACKEND = "apps.identity.accounts.AccountBackend"
AUDIT_TRUNCATE_TRIGGER = "platform_auditevent_no_truncate"
# Roles belong to the whole database server, so test runs side by side each need their own.
PROBE_ROLE = f"benems_rls_probe_{os.getpid()}"
GOOD_PASSWORD = "correct horse battery staple 42"  # noqa: S105 (test-only value)


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--part", type=Part.read, help="run one share of all test files, such as 2/5")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    part: Part | None = config.getoption("--part")
    if part is None:
        return
    file_of = {item: item.nodeid.partition("::")[0] for item in items}
    chosen = part.files(set(file_of.values()))
    config.hook.pytest_deselected(items=[item for item in items if file_of[item] not in chosen])
    items[:] = [item for item in items if file_of[item] in chosen]


def grant(user: AppUser, role: Role, scope_type: ScopeType = ScopeType.ORGANIZATION, **extra: Any) -> RoleGrant:
    """Without an approver this is access the way a first administrator gets it, which needs nobody's authority."""
    if role in TIME_BOXED_ROLES:
        extra.setdefault("valid_until", extra.get("valid_from", timezone.now()) + timedelta(days=30))
    with rls_transaction(SYSTEM_CONTEXT), without_an_approver():
        return RoleGrant.objects.create(
            user=user,
            role=role.value,
            scope_type=scope_type.value,
            is_resource_pinned=role is Role.EXTERNAL_GUEST,
            **extra,
        )


def appoint_to_safeguarding(
    target: AppUser,
    proposer: AppUser,
    approver: AppUser,
    clearance: SafeguardingClearance = SafeguardingClearance.FOCAL_POINT,
    scope: ScopeNode | None = None,
) -> SafeguardingAppointmentApproval:
    """An appointment two custodians agreed, which either of them can now carry out."""
    kind = ScopeType(scope.kind) if scope else ScopeType.ORGANIZATION
    request = AppointmentRequest(target.pk, kind, clearance, "VET-7", "Cover the retreat", scope.pk if scope else None)
    item = propose_appointment(proposer, request)
    return approve_appointment(approver, item.pk, "Checked")


@contextmanager
def restored_from_backup() -> Iterator[None]:
    """Rows put back by a restore, which bypasses the rules on access."""
    if connection.vendor != "postgresql":
        yield
        return
    trigger = "identity_guard_grant_delegation"
    with connection.cursor() as cursor:
        cursor.execute(f"ALTER TABLE identity_rolegrant DISABLE TRIGGER {trigger}")
        yield
        cursor.execute(f"ALTER TABLE identity_rolegrant ENABLE TRIGGER {trigger}")


@contextmanager
def under(chosen: RoleGrant | None) -> Iterator[None]:
    """Run the block as a request that chose this grant would; None is a call that chose nothing."""
    token = current_active_grant_id.set(chosen.pk if chosen else None)
    try:
        yield
    finally:
        current_active_grant_id.reset(token)


def context_of(user: AppUser, chosen: RoleGrant | None = None) -> ActorContext:
    """What a request of this person carries to the database: the chosen grant, or their only one, or none."""
    ctx = actor_context_for_user(user)
    assert ctx is not None
    if chosen is not None:
        return replace(ctx, active_grant_id=chosen.pk)
    try:
        return replace(ctx, active_grant_id=only_grant(user))
    except CompartmentRequiredError:
        return ctx


def choose(client: Client, chosen: RoleGrant) -> Client:
    """Every later request of ``client`` names this grant."""
    client.defaults["HTTP_X_ACTIVE_GRANT_ID"] = str(chosen.pk)
    return client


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
def one_transaction_for_several(settings: Any) -> None:
    """For a test that runs in one transaction what would be several requests, each starting its locks afresh."""
    settings.CHECK_LOCK_ORDER = False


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
    with django_db_blocker.unblock():
        allow_emptying_tables()


def allow_emptying_tables() -> None:
    """Transactional tests empty the tables with TRUNCATE between tests, which append-only tables refuse.
    Every no-truncate trigger is switched off for the test database; a test that checks one switches it
    back on inside its own transaction. Migrating creates the triggers switched on, so a test that runs
    migrations calls this afterwards."""
    if connection.vendor == "postgresql":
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
def production_database(db: None) -> None:
    if connection.vendor != "postgresql":
        pytest.skip("Needs the production database engine.")


# The database cleans tables up on its own schedule. A cleanup that starts between the grants below and a later
# change of owner waits for the first while it blocks the second, so the test would fail with a deadlock.
KEEP_CLEANUP_AWAY = """
DO $$
BEGIN
    EXECUTE (
        SELECT 'LOCK TABLE ' || string_agg(format('public.%I', tablename), ', ' ORDER BY tablename)
            || ' IN SHARE UPDATE EXCLUSIVE MODE'
        FROM pg_tables WHERE schemaname = 'public'
    );
END;
$$
"""


RESTRICTED_FUNCTION_MIGRATIONS = (
    "apps.identity.migrations.0011_scope_lookup_rights",
    "apps.identity.migrations.0013_active_grant_checks",
    "apps.identity.migrations.0014_safeguarding_clearance",
    "apps.identity.migrations.0015_owner_functions_not_public",
    "apps.missions.migrations.0002_mission_rules",
    "apps.identity.migrations.0018_grant_delegation_guard",
    "apps.workspaces.migrations.0002_committee_rules",
    "apps.beneficiaries.migrations.0006_adult_transition_rules",
    "apps.identity.migrations.0019_donor_partner_role",
    "apps.donors.migrations.0002_donor_rules",
    "apps.messaging.migrations.0004_encrypted_chat_rules",
    "apps.calls.migrations.0002_call_rules",
    "apps.scholarships.migrations.0005_rubric_and_score_rules",
    "apps.finance.migrations.0005_ledger_rules",
)


def _function_grants() -> list[str]:
    """The migrations' own statements, so the probe can call exactly what a deployed role can."""
    return [
        statement
        for name in RESTRICTED_FUNCTION_MIGRATIONS
        for statement in importlib.import_module(name).FORWARD_SQL
        if "GRANT EXECUTE ON FUNCTION" in statement
    ]


@pytest.fixture
def probe_role(production_database: None) -> str:
    """A role without BYPASSRLS, the way the application connects in production.

    CREATE ROLE is transactional, so the test's rollback removes it again.
    """
    with connection.cursor() as cursor:
        cursor.execute(KEEP_CLEANUP_AWAY)
        cursor.execute(f"CREATE ROLE {PROBE_ROLE} NOLOGIN NOSUPERUSER NOBYPASSRLS")
        cursor.execute(f"GRANT USAGE ON SCHEMA public TO {PROBE_ROLE}")
        cursor.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {PROBE_ROLE}")
        cursor.execute(f"GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO {PROBE_ROLE}")
        # A deployment makes these grants when it migrates, because its role exists by then.
        for statement in _function_grants():
            cursor.execute(statement)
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
def application_role(request: pytest.FixtureRequest, db: None) -> None:
    """Run the whole test as a role that row-level security applies to, so a query a policy would refuse in
    production fails here too. Other databases have no such role and run the test as they are."""
    if connection.vendor != "postgresql":
        return
    request.getfixturevalue("probe_role")
    with connection.cursor() as cursor:
        cursor.execute(f"GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO {PROBE_ROLE}")
        cursor.execute(f"SET LOCAL ROLE {PROBE_ROLE}")

"""The database grant check that row-level security policies use, and the shared append-only guard.

Runs as a role without BYPASSRLS, the way the application connects in production."""

from __future__ import annotations

import itertools
import uuid
from datetime import timedelta
from typing import Any

import pytest
from django.db import DatabaseError, connection, transaction
from django.utils import timezone

from apps.identity.domain.roles import ORGANIZATION_SCOPE_FORBIDDEN_ROLES, RETREAT_SCOPES, Role, ScopeType
from apps.identity.models import AppUser, RoleGrant, ScopeNode
from apps.identity.services.authorization import grant_facts
from apps.identity.services.scopes import resolve_scope
from apps.platform.db.append_only import append_only_sql
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.conftest import AUDIT_TRUNCATE_TRIGGER, as_probe, context_of, grant, no_truncate_triggers, register_scope

pytestmark = [pytest.mark.production_database, pytest.mark.django_db]

_users = itertools.count(1)


@pytest.fixture(autouse=True)
def _production_database_only() -> None:
    if connection.vendor != "postgresql":
        pytest.skip("Needs the production database engine")


def holds(user: AppUser | None, roles: list[str], kind: str, target_id: uuid.UUID | None) -> bool:
    with as_probe(context_of(user) if user else None), connection.cursor() as cursor:
        cursor.execute("SELECT app_has_grant(%s, %s, %s)", [kind, target_id, roles])
        return bool(cursor.fetchone()[0])


def granted(user: AppUser, kind: str, roles: list[str], chosen: RoleGrant | None = None) -> set[uuid.UUID]:
    with as_probe(context_of(user, chosen)), connection.cursor() as cursor:
        cursor.execute("SELECT app_granted_scope_ids(%s, %s), app_has_org_grant(%s)", [kind, roles, roles])
        ids, org = cursor.fetchone()
        assert ids is not None
        # Following an event to its retreats reads the registry in system context only for that query.
        cursor.execute("SELECT app_is_system(), count(*) FROM identity_scopenode")
        assert cursor.fetchone() == (False, 0)
        return set(ids) | ({uuid.UUID(int=0)} if org else set())


def evaluator_says(user: AppUser, row: RoleGrant, roles: list[str], kind: ScopeType, target: ScopeNode | None) -> bool:
    with rls_transaction(SYSTEM_CONTEXT):
        resolved = resolve_scope(kind, target.pk if target else None, "")
    facts = grant_facts(row)
    return (
        user.access_refusal() is None
        and facts.is_live(timezone.now())
        and facts.role.value in roles
        and facts.covers(resolved.target, resolved.ancestors)
    )


def new_user() -> AppUser:
    return AppUser.objects.create_user(f"holder{next(_users)}@example.invalid")


@pytest.fixture
def scopes(db: None) -> dict[str, ScopeNode]:
    nakuru = register_scope(ScopeType.EVENT, "Nakuru 2027")
    mombasa = register_scope(ScopeType.EVENT, "Mombasa 2027")
    return {
        "nakuru": nakuru,
        "mombasa": mombasa,
        "nakuru-day": register_scope(ScopeType.RETREAT_DAY, "Day 1", nakuru),
        "nakuru-session": register_scope(ScopeType.RETREAT_SESSION, "Morning", nakuru),
        "mombasa-day": register_scope(ScopeType.RETREAT_DAY, "Day 1", mombasa),
        "school": register_scope(ScopeType.SCHOOL, "Kisumu Girls"),
    }


GRANTS: list[tuple[str, Role, ScopeType, str | None, dict[str, Any]]] = [
    ("organization", Role.RECORDS_STEWARD, ScopeType.ORGANIZATION, None, {}),
    ("event", Role.EVENT_COORDINATOR, ScopeType.EVENT, "nakuru", {}),
    ("event and children", Role.EVENT_COORDINATOR, ScopeType.EVENT, "nakuru", {"include_descendants": True}),
    ("retreat day", Role.EVENT_COORDINATOR, ScopeType.RETREAT_DAY, "nakuru-day", {}),
    ("school", Role.SCHOOL_REPRESENTATIVE, ScopeType.SCHOOL, "school", {}),
    ("label only", Role.EVENT_COORDINATOR, ScopeType.EVENT, None, {"scope_ref": "Nakuru 2027"}),
    ("revoked", Role.EVENT_COORDINATOR, ScopeType.EVENT, "nakuru", {"revoked_at": timezone.now()}),
    (
        "not started",
        Role.EVENT_COORDINATOR,
        ScopeType.EVENT,
        "nakuru",
        {"valid_from": timezone.now() + timedelta(days=1)},
    ),
    (
        "ended",
        Role.EVENT_COORDINATOR,
        ScopeType.EVENT,
        "nakuru",
        {
            "valid_from": timezone.now() - timedelta(days=2),
            "valid_until": timezone.now() - timedelta(days=1),
        },
    ),
]
TARGETS: list[tuple[ScopeType, str | None]] = [
    (ScopeType.ORGANIZATION, None),
    (ScopeType.EVENT, "nakuru"),
    (ScopeType.EVENT, "mombasa"),
    (ScopeType.RETREAT_DAY, "nakuru-day"),
    (ScopeType.RETREAT_SESSION, "nakuru-session"),
    (ScopeType.RETREAT_DAY, "mombasa-day"),
    (ScopeType.SCHOOL, "school"),
]


@pytest.mark.parametrize(("label", "role", "scope_type", "scope_key", "extra"), GRANTS, ids=[g[0] for g in GRANTS])
def test_the_database_check_agrees_with_the_policy_evaluator(
    probe_role: str,
    scopes: dict[str, ScopeNode],
    label: str,
    role: Role,
    scope_type: ScopeType,
    scope_key: str | None,
    extra: dict[str, Any],
) -> None:
    user = new_user()
    scope_id = scopes[scope_key].pk if scope_key else None
    row = grant(user, role, scope_type, scope_id=scope_id, **extra)
    for roles in ([role.value], [Role.SYSTEM_ADMIN.value], [Role.SYSTEM_ADMIN.value, role.value]):
        for kind, target_key in TARGETS:
            target = scopes[target_key] if target_key else None
            expected = evaluator_says(user, row, roles, kind, target)
            actual = holds(user, roles, kind.value, target.pk if target else None)
            assert actual == expected, (label, roles, kind, target_key)


def test_an_event_grant_with_children_covers_its_retreats_only(probe_role: str, scopes: dict[str, ScopeNode]) -> None:
    user = new_user()
    grant(user, Role.EVENT_COORDINATOR, ScopeType.EVENT, scope_id=scopes["nakuru"].pk, include_descendants=True)
    roles = [Role.EVENT_COORDINATOR.value]
    assert holds(user, roles, "RETREAT_DAY", scopes["nakuru-day"].pk)
    assert holds(user, roles, "RETREAT_SESSION", scopes["nakuru-session"].pk)
    assert not holds(user, roles, "RETREAT_DAY", scopes["mombasa-day"].pk)
    assert not holds(user, roles, "RETREAT_SESSION", scopes["nakuru-day"].pk)


def test_an_inactive_or_recovering_account_holds_nothing(probe_role: str) -> None:
    roles = [Role.RECORDS_STEWARD.value]
    for change in ({"is_active": False}, {"deactivated_at": timezone.now()}, {"recovery_pending": True}):
        user = new_user()
        grant(user, Role.RECORDS_STEWARD)
        assert holds(user, roles, "ORGANIZATION", None)
        with rls_transaction(SYSTEM_CONTEXT):
            AppUser.objects.filter(pk=user.pk).update(**change)
        user.refresh_from_db()
        assert not holds(user, roles, "ORGANIZATION", None), change


def test_the_set_forms_list_covered_scopes_of_the_chosen_grant_alone(
    probe_role: str, scopes: dict[str, ScopeNode]
) -> None:
    user = new_user()
    roles = [Role.EVENT_COORDINATOR.value]
    assert granted(user, "EVENT", roles) == set()
    event = grant(user, Role.EVENT_COORDINATOR, ScopeType.EVENT, scope_id=scopes["nakuru"].pk, include_descendants=True)
    day = grant(user, Role.EVENT_COORDINATOR, ScopeType.RETREAT_DAY, scope_id=scopes["mombasa-day"].pk)
    other_role = grant(user, Role.RECORDS_STEWARD, ScopeType.EVENT, scope_id=scopes["mombasa"].pk)
    everywhere = grant(user, Role.EVENT_COORDINATOR)
    assert granted(user, "EVENT", roles, event) == {scopes["nakuru"].pk}
    assert granted(user, "RETREAT_DAY", roles, event) == {scopes["nakuru-day"].pk}
    assert granted(user, "RETREAT_SESSION", roles, event) == {scopes["nakuru-session"].pk}
    assert granted(user, "RETREAT_DAY", roles, day) == {scopes["mombasa-day"].pk}
    assert granted(user, "EVENT", roles, other_role) == set()
    assert granted(user, "SCHOOL", roles, everywhere) == {uuid.UUID(int=0)}
    # Several grants and no choice between them count for nothing.
    assert granted(user, "EVENT", roles) == set()


def test_holding_a_role_anywhere_counts_a_label_only_grant(probe_role: str) -> None:
    user = new_user()
    roles = [Role.GRADUATE.value]
    with as_probe(context_of(user)), connection.cursor() as cursor:
        cursor.execute("SELECT app_has_role(%s)", [roles])
        assert cursor.fetchone()[0] is False
    grant(user, Role.GRADUATE, ScopeType.SCHOOL, scope_ref="Kisumu Girls")
    with as_probe(context_of(user)), connection.cursor() as cursor:
        cursor.execute("SELECT app_has_role(%s), app_has_role(%s)", [roles, [Role.RECORDS_STEWARD.value]])
        assert cursor.fetchone() == (True, False)


def test_without_an_actor_nothing_is_held(probe_role: str) -> None:
    grant(new_user(), Role.RECORDS_STEWARD)
    assert not holds(None, [Role.RECORDS_STEWARD.value], "ORGANIZATION", None)


def test_another_persons_grant_never_counts(probe_role: str) -> None:
    grant(new_user(), Role.RECORDS_STEWARD)
    assert not holds(new_user(), [Role.RECORDS_STEWARD.value], "ORGANIZATION", None)


def test_the_check_names_the_same_role_and_scope_values_as_the_code() -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT string_agg(prosrc, ' ') FROM pg_proc WHERE proname IN ('app_has_org_grant', 'app_retreats_under')"
        )
        source = cursor.fetchone()[0]
    for role in ORGANIZATION_SCOPE_FORBIDDEN_ROLES:
        assert f"'{role.value}'" in source
    for kind in RETREAT_SCOPES:
        assert f"'{kind.value}'" in source


def _scratch_table(cursor: Any) -> str:
    table = "scratch_ledger"
    cursor.execute("CREATE TABLE scratch_ledger (id int PRIMARY KEY, note text)")
    forward, _ = append_only_sql(table)
    for statement in forward:
        cursor.execute(statement)
    cursor.execute("INSERT INTO scratch_ledger VALUES (1, 'kept')")
    return table


@pytest.mark.parametrize(
    "statement", ["UPDATE scratch_ledger SET note = 'x'", "DELETE FROM scratch_ledger", "TRUNCATE scratch_ledger"]
)
def test_an_append_only_table_refuses_changes_and_names_itself(statement: str) -> None:
    with connection.cursor() as cursor:
        table = _scratch_table(cursor)
        with pytest.raises(DatabaseError, match=f"{table} is append-only") as caught, transaction.atomic():
            cursor.execute(statement)
        assert getattr(caught.value.__cause__, "sqlstate", None) == "42501"


def test_append_only_reverse_removes_both_triggers() -> None:
    with connection.cursor() as cursor:
        _, reverse = append_only_sql(_scratch_table(cursor))
        for statement in reverse:
            cursor.execute(statement)
        cursor.execute("UPDATE scratch_ledger SET note = 'changed'")
        cursor.execute("TRUNCATE scratch_ledger")


def test_append_only_sql_refuses_a_table_name_that_is_not_plain() -> None:
    with pytest.raises(ValueError, match="plain table name"):
        append_only_sql("ledger; DROP TABLE identity_appuser")


def test_the_test_setup_finds_every_no_truncate_trigger() -> None:
    with connection.cursor() as cursor:
        table = _scratch_table(cursor)
        found = no_truncate_triggers(cursor)
    assert ("platform_auditevent", AUDIT_TRUNCATE_TRIGGER) in found
    assert ("platform_restoretombstone", "platform_restoretombstone_no_truncate") in found
    assert (table, f"{table}_no_truncate") in found

"""The scope migrations run on rows written before names were folded and scopes registered."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from tests.conftest import allow_emptying_tables

pytestmark = pytest.mark.django_db(transaction=True)

BEFORE = [("identity", "0003_role_labels_and_one_pending_recovery")]


def _migrate(targets: list[tuple[str, str]]) -> Any:
    executor = MigrationExecutor(connection)
    executor.migrate(targets)
    return executor.loader.project_state(targets).apps


@pytest.fixture
def old_apps() -> Iterator[Any]:
    # Rolling identity back also removes other modules' tables and guards that depend on it, so restore every module.
    latest = MigrationExecutor(connection).loader.graph.leaf_nodes()
    apps = _migrate(BEFORE)
    apps.latest = latest
    yield apps
    _empty(_migrate(latest))
    allow_emptying_tables()


def _system() -> None:
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT set_config('app.is_system', 'on', false)")


def _empty(apps: Any) -> None:
    _system()
    for name in ("RoleGrant", "Invitation", "ScopeNode", "AppUser"):
        apps.get_model("identity", name).objects.all().delete()
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("RESET app.is_system")


def _grant(apps: Any, user: Any, **fields: Any) -> Any:
    return apps.get_model("identity", "RoleGrant").objects.create(
        user=user, role="Event coordinator", valid_from=timezone.now() - timedelta(days=30), **fields
    )


def test_old_rows_become_registered_or_folded_scopes(old_apps: Any) -> None:
    _system()
    user = old_apps.get_model("identity", "AppUser").objects.create(email="holder@example.invalid")
    long_name = "N" * 128
    same = [_grant(old_apps, user, scope_type="EVENT", scope_id=uuid.uuid4(), scope_ref=long_name) for _ in range(2)]
    expired = _grant(
        old_apps, user, scope_type="SCHOOL", scope_ref="Moi  Girls", valid_until=timezone.now() - timedelta(days=1)
    )
    live = _grant(old_apps, user, scope_type="SCHOOL", scope_ref="MOI GIRLS")
    kept = _grant(old_apps, user, scope_type="SCHOOL", scope_ref="Stra\u00dfe")
    merged = _grant(old_apps, user, scope_type="SCHOOL", scope_ref="STRASSE", sensitivity_tier="restricted")
    nameless = _grant(old_apps, user, scope_type="SCHOOL", scope_ref="")

    apps = _migrate(old_apps.latest)
    _system()
    grants = {grant.pk: grant for grant in apps.get_model("identity", "RoleGrant").objects.all()}
    names = set(apps.get_model("identity", "ScopeNode").objects.values_list("name", flat=True))
    assert len(names) == 2
    assert all(len(name) <= 128 for name in names)
    assert all(grants[grant.pk].revoked_at is None for grant in same)
    assert grants[expired.pk].revoked_at is not None
    assert (grants[live.pk].revoked_at, grants[live.pk].scope_key) == (None, "moi girls")
    assert grants[kept.pk].sensitivity_tier == "restricted"
    assert grants[merged.pk].revocation_reason == f"Merged into grant {kept.pk}."
    assert grants[nameless.pk].revoked_at is not None


def test_nothing_changes_when_a_retreat_row_cannot_be_registered(old_apps: Any) -> None:
    _system()
    user = old_apps.get_model("identity", "AppUser").objects.create(email="holder@example.invalid")
    organization = _grant(old_apps, user, scope_type="ORGANIZATION", scope_id=uuid.uuid4())
    retreat = _grant(old_apps, user, scope_type="RETREAT_DAY", scope_ref="Day 1")
    with pytest.raises(RuntimeError):
        _migrate(old_apps.latest)
    _system()
    grants = old_apps.get_model("identity", "RoleGrant").objects
    assert grants.get(pk=organization.pk).scope_id is not None
    grants.filter(pk=retreat.pk).delete()


def test_access_by_label_joins_the_scope_registered_under_that_label(old_apps: Any) -> None:
    _system()
    users = old_apps.get_model("identity", "AppUser").objects
    by_id, by_label = (users.create(email=f"{name}@example.invalid") for name in ("first", "second"))
    scope_id = uuid.uuid4()
    held = _grant(old_apps, by_id, scope_type="EVENT", scope_id=scope_id, scope_ref="Nakuru")
    duplicate = _grant(old_apps, by_id, scope_type="EVENT", scope_ref="NAKURU")
    labelled = _grant(old_apps, by_label, scope_type="EVENT", scope_ref="nakuru")

    apps = _migrate(old_apps.latest)
    _system()
    grants = {grant.pk: grant for grant in apps.get_model("identity", "RoleGrant").objects.all()}
    assert (grants[labelled.pk].scope_id, grants[labelled.pk].scope_ref) == (scope_id, "Nakuru")
    assert (grants[held.pk].revoked_at, grants[held.pk].scope_id) == (None, scope_id)
    assert grants[duplicate.pk].revoked_at is not None

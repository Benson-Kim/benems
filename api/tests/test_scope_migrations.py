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


def _user(apps: Any, name: str) -> Any:
    return apps.get_model("identity", "AppUser").objects.create(email=f"{name}@example.invalid")


def _labels_to_fold(apps: Any) -> dict[str, Any]:
    user, long_name = _user(apps, "holder"), "N" * 128
    day_ago = timezone.now() - timedelta(days=1)
    return {
        "same": [_grant(apps, user, scope_type="EVENT", scope_id=uuid.uuid4(), scope_ref=long_name) for _ in range(2)],
        "expired": _grant(apps, user, scope_type="SCHOOL", scope_ref="Moi  Girls", valid_until=day_ago),
        "live": _grant(apps, user, scope_type="SCHOOL", scope_ref="MOI GIRLS"),
        "kept": _grant(apps, user, scope_type="SCHOOL", scope_ref="Stra\u00dfe"),
        "merged": _grant(apps, user, scope_type="SCHOOL", scope_ref="STRASSE", sensitivity_tier="restricted"),
        "nameless": _grant(apps, user, scope_type="SCHOOL", scope_ref=""),
    }


def _check_registered_or_folded(rows: dict[str, Any], grants: dict[Any, Any], names: set[str]) -> None:
    assert len(names) == 2
    assert all(len(name) <= 128 for name in names)
    assert all(grants[grant.pk].revoked_at is None for grant in rows["same"])
    assert grants[rows["expired"].pk].revoked_at is not None
    live, kept = grants[rows["live"].pk], grants[rows["kept"].pk]
    assert (live.revoked_at, live.scope_key) == (None, "moi girls")
    assert kept.sensitivity_tier == "restricted"
    assert grants[rows["merged"].pk].revocation_reason == f"Merged into grant {kept.pk}."
    assert grants[rows["nameless"].pk].revoked_at is not None


def _labels_to_join(apps: Any) -> dict[str, Any]:
    by_id, by_label = _user(apps, "first"), _user(apps, "second")
    return {
        "held": _grant(apps, by_id, scope_type="EVENT", scope_id=uuid.uuid4(), scope_ref="Nakuru"),
        "duplicate": _grant(apps, by_id, scope_type="EVENT", scope_ref="NAKURU"),
        "labelled": _grant(apps, by_label, scope_type="EVENT", scope_ref="nakuru"),
    }


def _check_joined(rows: dict[str, Any], grants: dict[Any, Any]) -> None:
    scope_id = rows["held"].scope_id
    held, labelled = grants[rows["held"].pk], grants[rows["labelled"].pk]
    assert (labelled.scope_id, labelled.scope_ref) == (scope_id, "Nakuru")
    assert (held.revoked_at, held.scope_id) == (None, scope_id)
    assert grants[rows["duplicate"].pk].revoked_at is not None


def _check_unchanged(apps: Any, organization: Any) -> None:
    assert apps.get_model("identity", "RoleGrant").objects.get(pk=organization.pk).scope_id is not None


# One test, because taking every table back to the first rows and forward again takes minutes.
def test_old_rows_become_registered_joined_or_folded_scopes_once_each_can_be(old_apps: Any) -> None:
    _system()
    to_fold, to_join = _labels_to_fold(old_apps), _labels_to_join(old_apps)
    traveller = _user(old_apps, "traveller")
    organization = _grant(old_apps, traveller, scope_type="ORGANIZATION", scope_id=uuid.uuid4())
    retreat = _grant(old_apps, traveller, scope_type="RETREAT_DAY", scope_ref="Day 1")

    with pytest.raises(RuntimeError, match="on a retreat day"):
        _migrate(old_apps.latest)
    _system()
    _check_unchanged(old_apps, organization)
    old_apps.get_model("identity", "RoleGrant").objects.filter(pk=retreat.pk).delete()

    apps = _migrate(old_apps.latest)
    _system()
    grants = {grant.pk: grant for grant in apps.get_model("identity", "RoleGrant").objects.all()}
    names = set(apps.get_model("identity", "ScopeNode").objects.values_list("name", flat=True))
    names.remove("Nakuru")
    _check_registered_or_folded(to_fold, grants, names)
    _check_joined(to_join, grants)

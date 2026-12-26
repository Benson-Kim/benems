"""Append-only tables whose rows end after a set time: only the purge may delete, and only what is due."""

from __future__ import annotations

import uuid
from collections.abc import Sequence

import pytest
from django.db import DatabaseError, connection, transaction

from apps.platform.db.append_only import purgeable_append_only_sql
from apps.platform.services.rls import SYSTEM_CONTEXT, ActorContext, rls_transaction

pytestmark = [
    pytest.mark.production_database,
    pytest.mark.django_db,
    pytest.mark.usefixtures("production_database"),
]
HELD, FREE = uuid.UUID(int=1), uuid.UUID(int=2)
ACTOR = ActorContext(actor_id=FREE, role="", scope_kind="", scope_ref="")


def _run(statement: str, params: Sequence[uuid.UUID] | None = None) -> int:
    with connection.cursor() as cursor:
        cursor.execute(statement, params)
        return int(cursor.rowcount)


@pytest.fixture(autouse=True)
def _table(production_database: None) -> None:
    _run("CREATE TABLE kept_for_a_time (id integer PRIMARY KEY, person_id text, read_at timestamptz NOT NULL)")
    for statement in purgeable_append_only_sql(
        "kept_for_a_time", since="read_at", days=30, about=("beneficiary", "person_id")
    )[0]:
        _run(statement)
    _run(
        "INSERT INTO kept_for_a_time VALUES (1, %s, now() - interval '31 days'), (2, %s, now() - interval '29 days'), "
        "(3, %s, now() - interval '31 days'), (4, NULL, now() - interval '31 days'), "
        "(5, '', now() - interval '31 days')",
        [FREE, FREE, HELD],
    )
    with rls_transaction(SYSTEM_CONTEXT):
        _run(
            "INSERT INTO retention_legalhold (id, subject_kind, subject_id, hold_scope_key, hold_origin, reason, "
            "placed_at) VALUES (gen_random_uuid(), 'beneficiary', %s, 'k', 'manual', 'r', now())",
            [HELD],
        )


def _refused(statement: str, *, purging: bool = True, context: ActorContext = SYSTEM_CONTEXT) -> bool:
    sqlstate = ""
    try:
        with transaction.atomic(), rls_transaction(context):
            if purging:
                _run("SELECT set_config('app.retention_purge', 'on', true)")
            _run(statement)
            transaction.set_rollback(True)
    except DatabaseError as error:
        sqlstate = getattr(error.__cause__, "sqlstate", "")
    assert sqlstate in ("", "42501")
    return sqlstate == "42501"


@pytest.mark.parametrize("purging", [True, False])
def test_nothing_is_ever_changed_or_emptied(purging: bool) -> None:
    assert _refused("UPDATE kept_for_a_time SET read_at = now() WHERE id = 1", purging=purging)
    assert _refused("TRUNCATE kept_for_a_time", purging=purging)


def test_the_purge_deletes_what_is_due_and_about_nobody_under_a_hold() -> None:
    refused = {row: _refused(f"DELETE FROM kept_for_a_time WHERE id = {row}") for row in (1, 2, 3, 4, 5)}  # noqa: S608
    assert refused == {1: False, 2: True, 3: True, 4: False, 5: False}


def test_the_guard_looks_temporary_objects_up_last() -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT proconfig FROM pg_catalog.pg_proc WHERE proname = 'app_refuse_change_unless_retention_purge'"
        )
        assert cursor.fetchone() == (["search_path=pg_catalog, public, pg_temp"],)


def test_nobody_else_deletes_what_is_due() -> None:
    due = "DELETE FROM kept_for_a_time WHERE id = 1"
    assert _refused(due, purging=False)
    assert _refused(due, context=ACTOR)


def test_only_plain_names_reach_the_statement() -> None:
    with pytest.raises(ValueError, match="plain table name"):
        purgeable_append_only_sql("a; DROP TABLE b", since="read_at", days=1)
    with pytest.raises(ValueError, match="plain table name"):
        purgeable_append_only_sql("a", since="read_at'", days=1)
    with pytest.raises(ValueError, match="kind of person"):
        purgeable_append_only_sql("a", since="read_at", days=1, about=("x'y", "person_id"))
    with pytest.raises(ValueError, match="a day"):
        purgeable_append_only_sql("a", since="read_at", days=0)

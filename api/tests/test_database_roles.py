"""The roles file in infra/database gives the application exactly the rights it needs."""

from __future__ import annotations

from pathlib import Path

import pytest
from django.conf import settings
from django.db import DatabaseError, connection, transaction

pytestmark = [pytest.mark.production_database, pytest.mark.django_db, pytest.mark.security_authz]
ROLES_FILE = Path(settings.BASE_DIR).parent / "infra" / "database" / "roles.sql"


@pytest.fixture(autouse=True)
def _roles() -> None:
    """Creating roles is transactional, so the test's rollback removes them again."""
    if connection.vendor != "postgresql":
        pytest.skip("Needs the production database engine")
    with connection.cursor() as cursor:
        cursor.execute(ROLES_FILE.read_text(encoding="utf-8"))
        cursor.execute("SET LOCAL ROLE benems_migrator")
        cursor.execute("CREATE TABLE ledger (id bigserial PRIMARY KEY, note text)")
        cursor.execute("ALTER TABLE ledger ENABLE ROW LEVEL SECURITY")
        cursor.execute("ALTER TABLE ledger FORCE ROW LEVEL SECURITY")
        cursor.execute("CREATE POLICY own ON ledger USING (note = 'mine') WITH CHECK (note = 'mine')")
        cursor.execute(
            "CREATE TRIGGER ledger_append_only BEFORE DELETE ON ledger"
            " FOR EACH ROW EXECUTE FUNCTION app_refuse_change()"
        )
        cursor.execute("SET LOCAL ROLE benems_runtime")


def test_neither_role_can_pass_row_security_or_create_roles() -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT bool_or(rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb OR rolreplication), count(*)"
            " FROM pg_roles WHERE rolname IN ('benems_migrator', 'benems_runtime')"
        )
        assert cursor.fetchone() == (False, 2)


def test_the_runtime_role_can_use_new_tables() -> None:
    with connection.cursor() as cursor:
        cursor.execute("INSERT INTO ledger (note) VALUES ('mine') RETURNING id")
        cursor.execute("UPDATE ledger SET note = 'mine'")
        assert cursor.rowcount == 1


@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO ledger (note) VALUES ('theirs')",
        "TRUNCATE ledger",
        "ALTER TABLE ledger DISABLE ROW LEVEL SECURITY",
        "ALTER TABLE ledger DISABLE TRIGGER ledger_append_only",
        "DROP TABLE ledger",
        "CREATE TABLE mine (id int)",
        "SET LOCAL ROLE benems_migrator",
        "SET LOCAL session_replication_role = 'replica'",
    ],
)
def test_the_runtime_role_cannot_weaken_the_database(statement: str) -> None:
    with connection.cursor() as cursor:
        cursor.execute("SET LOCAL SESSION AUTHORIZATION benems_runtime")
        with pytest.raises(DatabaseError), transaction.atomic():
            cursor.execute(statement)
        cursor.execute("RESET SESSION AUTHORIZATION")


@pytest.mark.parametrize(("role", "statement_timeout"), [("benems_runtime", "15s"), ("benems_migrator", "15min")])
def test_limits_hold_for_a_connection_that_asks_for_none(role: str, statement_timeout: str) -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT unnest(setconfig) FROM pg_db_role_setting WHERE setrole = %s::regrole", [role])
        limits = dict(item[0].split("=", 1) for item in cursor.fetchall())
    assert limits["search_path"] == "public"
    assert limits["statement_timeout"] == statement_timeout
    assert limits["lock_timeout"] == "5s"
    assert "idle_in_transaction_session_timeout" in limits


def test_only_the_runtime_role_may_call_new_functions() -> None:
    with connection.cursor() as cursor:
        cursor.execute("RESET ROLE")
        cursor.execute("CREATE ROLE benems_visitor")
        cursor.execute("SET LOCAL ROLE benems_migrator")
        cursor.execute("CREATE FUNCTION added_later() RETURNS int LANGUAGE sql AS 'SELECT 1'")
        cursor.execute(
            "SELECT has_function_privilege('benems_runtime', 'added_later()', 'EXECUTE'),"
            " has_function_privilege('benems_visitor', 'added_later()', 'EXECUTE')"
        )
        assert cursor.fetchone() == (True, False)

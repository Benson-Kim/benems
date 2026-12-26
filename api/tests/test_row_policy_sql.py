"""Names go into policy SQL as text, so anything that is not a plain name is refused before it gets there."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from apps.beneficiaries.db.row_access import owner_of, staff_over
from apps.platform.db.row_policies import (
    Policy,
    covers_scope,
    fixed_columns,
    holds_any,
    holds_org_wide,
    owner_reads_sql,
    restrict_function_sql,
    secure_table,
    through,
)

READ = Policy("staff_read", "SELECT", "true")


@pytest.mark.security_authz
@pytest.mark.parametrize(
    "build",
    [
        lambda: Policy("read; DROP TABLE x", "SELECT", "true"),
        lambda: Policy("read", "SELECT; DROP TABLE x", "true"),
        lambda: Policy("read", "select", "true"),
        lambda: Policy("read", "SELECT"),
        lambda: Policy("read", "SELECT", "true", "true"),
        lambda: Policy("add", "INSERT", "true"),
        lambda: Policy("change", "UPDATE", "true"),
        lambda: secure_table("a_table b", [READ]),
        lambda: secure_table("a_table", [READ, READ]),
        lambda: secure_table("a_table", [Policy("system", "SELECT", "true")]),
        lambda: secure_table("a" * 60, [READ]),
        lambda: fixed_columns("a_table", []),
        lambda: fixed_columns("a_table", ["id, x"]),
        lambda: fixed_columns("a_table", ["id"], name="x y"),
        lambda: covers_scope("SCHOOL', '", "school_id", ["Graduate"]),
        lambda: covers_scope("SCHOOL", "school_id OR true", ["Graduate"]),
        lambda: holds_any(["Graduate'] OR true --"]),
        lambda: holds_any([]),
        lambda: holds_org_wide(["Graduate'] OR true --"]),
        lambda: secure_table("a_table", [READ], system=("select",)),
        lambda: secure_table("a_table", [Policy("system_select", "SELECT", "true")], system=("SELECT",)),
        lambda: owner_reads_sql("a_table; x"),
        lambda: restrict_function_sql("a_function(uuid); DROP TABLE x", "a_table"),
        lambda: restrict_function_sql("a_function(uuid[])", "a_table x"),
        lambda: through("a_table x", "id", "true"),
        lambda: through("a_table", "id) OR (true", "true"),
        lambda: staff_over("b.id OR true", ["Graduate"]),
        lambda: owner_of("id = id", ["Graduate"]),
    ],
)
def test_anything_but_a_plain_name_is_refused(build: Callable[[], object]) -> None:
    with pytest.raises(ValueError, match=r"\w"):
        build()


def test_plain_names_build_the_statements_and_what_undoes_them() -> None:
    forward, reverse = secure_table("a_table", [READ])
    assert forward[2:] == [
        "CREATE POLICY a_table_system ON a_table FOR ALL USING ((SELECT app_is_system())) "
        "WITH CHECK ((SELECT app_is_system()))",
        "CREATE POLICY a_table_staff_read ON a_table FOR SELECT USING (true)",
    ]
    assert reverse[:2] == [
        "DROP POLICY IF EXISTS a_table_system ON a_table",
        "DROP POLICY IF EXISTS a_table_staff_read ON a_table",
    ]
    assert "NEW.school_id = ANY" in covers_scope("SCHOOL", "NEW.school_id", ["Records steward"])


def test_the_servers_own_work_can_be_kept_from_deleting() -> None:
    forward, _ = secure_table("a_table", [READ], system=("SELECT", "INSERT", "UPDATE"))
    system = [statement for statement in forward if "a_table_system" in statement]
    assert [statement.split(" FOR ")[1].split()[0] for statement in system] == ["SELECT", "INSERT", "UPDATE"]


def test_a_restricted_function_stays_with_the_readers_of_its_table() -> None:
    revoke, grant = restrict_function_sql("a_function(text, uuid[])", "a_table")
    assert revoke == "REVOKE ALL ON FUNCTION a_function(text, uuid[]) FROM PUBLIC"
    assert "public.a_table" in grant
    assert "GRANT EXECUTE ON FUNCTION a_function(text, uuid[]) TO" in grant

"""SQL for row-level security policies and protected columns, for use in migrations.

Applied migrations keep the SQL they ran, so a change here needs a new migration that replaces the policies
it affects. Names go into the SQL as text, so anything but a plain name, scope kind, role or command is refused.

A policy names its roles, because the actor's role setting is always empty and a rule written as "not a
graduate" would let an unknown account through. The grant lookups sit in scalar subqueries, so they run once
per statement and not once per row.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from string import Template

IS_ACTOR = "(SELECT app_actor_id())"
IS_SYSTEM = "(SELECT app_is_system())"
# Fires only from triggers made by fixed_columns().
REFUSE_COLUMN_CHANGE = (
    [
        """
        CREATE FUNCTION app_refuse_column_change() RETURNS trigger
        LANGUAGE plpgsql
        SET search_path = pg_catalog, public
        AS $$
        BEGIN
            RAISE EXCEPTION 'A fixed column of % cannot change', TG_TABLE_NAME USING ERRCODE = '42501';
        END;
        $$
        """
    ],
    ["DROP FUNCTION IF EXISTS app_refuse_column_change()"],
)

_NAME = re.compile(r"[a-z_][a-z0-9_]{0,62}")
_COLUMN = re.compile(r"((NEW|OLD|[a-z_][a-z0-9_]{0,62})\.)?[a-z_][a-z0-9_]{0,62}")
_KIND = re.compile(r"[A-Z][A-Z_]{0,31}")
_SIGNATURE = re.compile(r"[a-z_][a-z0-9_]{0,62}\([a-z0-9_\[\], ]*\)")
_ROLE = re.compile(r"[A-Za-z][A-Za-z ]{0,63}")
_THROUGH = Template("EXISTS (SELECT 1 FROM $table parent WHERE parent.id = $key AND $clause)")
# Which of USING and WITH CHECK each command takes.
_CLAUSES = {
    "ALL": {"using", "check"},
    "SELECT": {"using"},
    "INSERT": {"check"},
    "UPDATE": {"using", "check"},
    "DELETE": {"using"},
}


def _checked(pattern: re.Pattern[str], value: str, what: str) -> str:
    if not pattern.fullmatch(value):
        raise ValueError(f"Not a plain {what}: {value!r}")
    return value


def plain_name(value: str) -> str:
    return _checked(_NAME, value, "name")


def plain_column(value: str) -> str:
    """A column name, which may be qualified by a table, an alias, NEW or OLD."""
    return _checked(_COLUMN, value, "column name")


@dataclass(frozen=True, slots=True)
class Policy:
    name: str
    command: str
    using: str = ""
    check: str = ""

    def __post_init__(self) -> None:
        plain_name(self.name)
        if self.command not in _CLAUSES:
            raise ValueError(f"Not a policy command: {self.command!r}")
        given = {name for name, clause in (("using", self.using), ("check", self.check)) if clause}
        if given != _CLAUSES[self.command]:
            raise ValueError(f"A policy for {self.command} takes exactly: {', '.join(sorted(_CLAUSES[self.command]))}.")


def role_array(roles: Sequence[str]) -> str:
    if not roles:
        raise ValueError("Name at least one role.")
    return "ARRAY[" + ", ".join(f"'{_checked(_ROLE, role, 'role name')}'" for role in roles) + "]"


def covers_scope(kind: str, column: str, roles: Sequence[str]) -> str:
    """A live grant in one of ``roles`` reaches the scope whose id is in ``column``."""
    names = role_array(roles)
    return (
        f"((SELECT app_has_org_grant({names})) OR {plain_column(column)} = "
        f"ANY ((SELECT app_granted_scope_ids('{_checked(_KIND, kind, 'scope kind')}', {names}))::uuid[]))"
    )


def holds_any(roles: Sequence[str]) -> str:
    return f"(SELECT app_has_role({role_array(roles)}))"


def holds_org_wide(roles: Sequence[str]) -> str:
    return f"(SELECT app_has_org_grant({role_array(roles)}))"


def through(table: str, key: str, clause: str) -> str:
    """``clause`` about ``parent``, the row of ``table`` that ``key`` points at."""
    return _THROUGH.substitute(table=plain_name(table), key=plain_column(key), clause=clause)


def fixed_columns(
    table: str, columns: Sequence[str], *, name: str = "fixed_columns", even_for_the_system: bool = False
) -> tuple[list[str], list[str]]:
    """Forward and reverse statements that stop an UPDATE from changing ``columns``.

    A policy sees the row before or after a change but cannot compare the two, so who wrote a row, whom it is
    about and who may read it are protected by a trigger.
    """
    if not columns:
        raise ValueError("Name at least one column.")
    trigger = plain_name(f"{plain_name(table)}_{name}")
    before, after = (", ".join(f"{side}.{plain_name(column)}" for column in columns) for side in ("OLD", "NEW"))
    unless = "" if even_for_the_system else " AND NOT app_is_system()"
    forward = [
        f"CREATE TRIGGER {trigger} BEFORE UPDATE ON {table} FOR EACH ROW "
        f"WHEN (ROW({before}) IS DISTINCT FROM ROW({after}){unless}) "
        "EXECUTE FUNCTION app_refuse_column_change()"
    ]
    reverse = [f"DROP TRIGGER IF EXISTS {trigger} ON {table}"]
    return forward, reverse


def _system_policy(command: str) -> Policy:
    name = "system" if command == "ALL" else f"system_{command.lower()}"
    takes = _CLAUSES.get(command, set())
    return Policy(name, command, IS_SYSTEM if "using" in takes else "", IS_SYSTEM if "check" in takes else "")


def secure_table(
    table: str, policies: Sequence[Policy], *, system: Sequence[str] = ("ALL",)
) -> tuple[list[str], list[str]]:
    """Forward and reverse statements that turn row-level security on, for the table's owner too.

    ``system`` lists the commands the server's own work may use, for a table whose rows not even it may delete.
    """
    plain_name(table)
    allowed = [*(_system_policy(command) for command in system), *policies]
    every = {plain_name(f"{table}_{policy.name}"): policy for policy in allowed}
    if len(every) != len(allowed):
        raise ValueError(f"Two policies of {table} share a name.")
    forward = [f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY", f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY"]
    for name, policy in every.items():
        using = f" USING ({policy.using})" if policy.using else ""
        check = f" WITH CHECK ({policy.check})" if policy.check else ""
        forward.append(f"CREATE POLICY {name} ON {table} FOR {policy.command}{using}{check}")

    def reverse() -> list[str]:
        return [
            *(f"DROP POLICY IF EXISTS {name} ON {table}" for name in every),
            f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY",
            f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY",
        ]

    return forward, reverse()


def owner_reads_sql(table: str) -> tuple[list[str], list[str]]:
    """Let the table's owner read it, and nobody else.

    Forced row-level security binds the owner too, so a helper that runs with the owner's rights would find
    nothing. The migrating role owns the table; the role the server connects with does not.
    """
    policy = plain_name(f"{plain_name(table)}_owner_read")
    reverse = [f"DROP POLICY IF EXISTS {policy} ON {table}"]
    return [f"CREATE POLICY {policy} ON {table} FOR SELECT TO CURRENT_USER USING (true)"], reverse


def owner_adds_sql(table: str) -> tuple[list[str], list[str]]:
    """Let the table's owner add rows, for a table that only a trigger running with the owner's rights fills."""
    policy = plain_name(f"{plain_name(table)}_owner_add")
    reverse = [f"DROP POLICY IF EXISTS {policy} ON {table}"]
    return [f"CREATE POLICY {policy} ON {table} FOR INSERT TO CURRENT_USER WITH CHECK (true)"], reverse


GRANT_TO_READERS = """
DO $$
DECLARE
    reader regrole;
BEGIN
    FOR reader IN
        SELECT DISTINCT entry.grantee::regrole
        FROM pg_class c, aclexplode(c.relacl) entry
        WHERE c.oid = 'public.@TABLE@'::regclass AND entry.privilege_type = 'SELECT' AND entry.grantee <> 0
    LOOP
        EXECUTE format('GRANT EXECUTE ON FUNCTION @SIGNATURE@ TO %s', reader);
    END LOOP;
END;
$$
"""


def restrict_function_sql(signature: str, table: str) -> list[str]:
    """Statements that take a function away from everyone except the roles that may read ``table``.

    A policy runs its functions with the rights of whoever queries, so those roles must keep it.
    """
    _checked(_SIGNATURE, signature, "function signature")
    plain_name(table)
    return [
        f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC",
        GRANT_TO_READERS.replace("@TABLE@", table).replace("@SIGNATURE@", signature),
    ]

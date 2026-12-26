"""Who a row about a beneficiary is open to, as SQL clauses for row-level security policies.

* ``staff_over``: a live grant in one of the roles reaches the beneficiary's school, and the beneficiary is not
  the actor nor a duplicate merged into the actor's own record.
* ``owner_of``: the actor is the linked beneficiary and still holds a live portal grant.
"""

from __future__ import annotations

from collections.abc import Sequence
from string import Template

from apps.platform.db.row_policies import IS_ACTOR, covers_scope, holds_any, plain_column, role_array

# A policy on the beneficiary table cannot select from that table, so a merged duplicate asks this function about
# the record it belongs to. The read runs in system context for one query, because the table's policies bind its
# owner too, and the caller's setting is put back.
STAFF_OVER_FUNCTION = (
    [
        """
        CREATE FUNCTION app_is_staff_over(target_id uuid, roles text[]) RETURNS boolean
        LANGUAGE plpgsql STABLE SECURITY DEFINER
        SET search_path = pg_catalog, public, pg_temp
        AS $$
        DECLARE
            caller_system text := COALESCE(current_setting('app.is_system', true), '');
            found_school uuid;
        BEGIN
            PERFORM set_config('app.is_system', 'on', true);
            SELECT b.school_id INTO found_school FROM public.beneficiaries_beneficiary b
            WHERE b.id = target_id AND b.user_id IS DISTINCT FROM app_actor_id();
            PERFORM set_config('app.is_system', caller_system, true);
            RETURN found_school IS NOT NULL AND app_has_grant('SCHOOL', found_school, roles);
        END;
        $$
        """
    ],
    ["DROP FUNCTION IF EXISTS app_is_staff_over(uuid, text[])"],
)


_STAFF_OVER = Template(
    "EXISTS (SELECT 1 FROM beneficiaries_beneficiary b WHERE b.id = $beneficiary_id AND $covered AND $not_own)"
)
_OWN_RECORD = Template(
    "($portal AND EXISTS (SELECT 1 FROM beneficiaries_beneficiary b WHERE b.$column = $value "
    "AND b.user_id = (SELECT app_actor_id()) AND b.archived_at IS NULL))"
)


def covers_school(school_id: str, roles: Sequence[str]) -> str:
    return covers_scope("SCHOOL", school_id, roles)


def not_own(roles: Sequence[str], row: str = "") -> str:
    """``row``, an alias of the beneficiary table, is neither the actor's record nor merged into it."""
    user, merged_into = (plain_column(f"{row}.{name}" if row else name) for name in ("user_id", "merged_into_id"))
    return (
        f"({user} IS DISTINCT FROM {IS_ACTOR} "
        f"AND ({merged_into} IS NULL OR app_is_staff_over({merged_into}, {role_array(roles)})))"
    )


def staff_over(beneficiary_id: str, roles: Sequence[str]) -> str:
    return _STAFF_OVER.substitute(
        beneficiary_id=plain_column(beneficiary_id),
        covered=covers_school("b.school_id", roles),
        not_own=not_own(roles, "b"),
    )


def owner_of(beneficiary_id: str, portal_roles: Sequence[str]) -> str:
    return _OWN_RECORD.substitute(column="id", value=plain_column(beneficiary_id), portal=holds_any(portal_roles))


def owner_at(school_id: str, portal_roles: Sequence[str]) -> str:
    """The actor's own beneficiary record is at this school."""
    return _OWN_RECORD.substitute(column="school_id", value=plain_column(school_id), portal=holds_any(portal_roles))

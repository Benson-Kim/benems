"""Row-level security counts one grant: the one the request or service call is bound to.

Without a bound grant, or with one that is not a live grant of the actor, every grant check answers no. The
lookups run with the owner's rights and change no setting, so nothing the caller runs beside them gains access.
"""

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from apps.platform.db.row_policies import owner_reads_sql, restrict_function_sql

ACCOUNT_READ, ACCOUNT_READ_REVERSE = owner_reads_sql("identity_appuser")
GRANT_READ, GRANT_READ_REVERSE = owner_reads_sql("identity_rolegrant")
REVISION = "app_actor_auth_revision()"
LIVE_ROWS = "app_live_grant_rows(text[])"

FORWARD_SQL = [
    *ACCOUNT_READ,
    *GRANT_READ,
    """
    CREATE OR REPLACE FUNCTION app_active_grant_id() RETURNS uuid
    LANGUAGE sql STABLE SET search_path = pg_catalog, public AS $$
        SELECT NULLIF(current_setting('app.active_grant_id', true), '')::uuid
    $$
    """,
    """
    CREATE OR REPLACE FUNCTION app_is_bootstrap_self_mode() RETURNS boolean
    LANGUAGE sql STABLE SET search_path = pg_catalog, public AS $$
        SELECT COALESCE(current_setting('app.compartment_mode', true), '') = 'bootstrap_self_only'
    $$
    """,
    """
    CREATE OR REPLACE FUNCTION app_actor_auth_revision() RETURNS integer
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
        SELECT u.authorization_revision FROM public.identity_appuser u WHERE u.id = public.app_actor_id()
    $$
    """,
    *restrict_function_sql(REVISION, "identity_appuser"),
    # The one statement of what makes a grant count.
    """
    CREATE OR REPLACE FUNCTION app_live_grant_rows(roles text[]) RETURNS SETOF public.identity_rolegrant
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
        SELECT g.*
        FROM public.identity_rolegrant g
        JOIN public.identity_appuser u ON u.id = g.user_id
        WHERE public.app_active_grant_id() IS NOT NULL
          AND g.id = public.app_active_grant_id()
          AND g.user_id = public.app_actor_id()
          AND u.is_active
          AND u.deactivated_at IS NULL
          AND NOT u.recovery_pending
          AND g.revoked_at IS NULL
          AND g.valid_from <= statement_timestamp()
          AND (g.valid_until IS NULL OR g.valid_until > statement_timestamp())
          AND g.role = ANY (roles)
    $$
    """,
    *restrict_function_sql(LIVE_ROWS, "identity_rolegrant"),
    # A grant pinned to one record never opens a whole scope. It is read as JSON because the column may not
    # exist yet; without it no grant is pinned.
    """
    CREATE OR REPLACE FUNCTION app_live_grants(roles text[])
    RETURNS TABLE (role text, scope_type text, scope_id uuid, include_descendants boolean)
    LANGUAGE sql STABLE SET search_path = pg_catalog, public AS $$
        SELECT g.role, g.scope_type, g.scope_id, g.include_descendants
        FROM public.app_live_grant_rows(roles) g
        WHERE NOT COALESCE((to_jsonb(g) ->> 'is_resource_pinned')::boolean, false)
    $$
    """,
    # Someone who has not chosen a grant yet may read their own to choose from, and otherwise only the chosen one.
    """
    ALTER POLICY identity_rolegrant_holder_read ON identity_rolegrant USING (
        user_id = (SELECT app_actor_id())
        AND ((SELECT app_is_bootstrap_self_mode()) OR id = (SELECT app_active_grant_id()))
    )
    """,
    """
    ALTER POLICY platform_idempotencyrecord_actor ON platform_idempotencyrecord
    USING ((SELECT app_is_system()) OR (
        actor_id = (SELECT app_actor_id()) AND (SELECT app_actor_is_usable())
        AND authorization_revision = (SELECT app_actor_auth_revision())
        AND active_grant_id IS NOT DISTINCT FROM (SELECT app_active_grant_id())
    ))
    WITH CHECK ((SELECT app_is_system()) OR (
        actor_id = (SELECT app_actor_id()) AND (SELECT app_actor_is_usable())
        AND authorization_revision = (SELECT app_actor_auth_revision())
        AND active_grant_id IS NOT DISTINCT FROM (SELECT app_active_grant_id())
    ))
    """,
]
REVERSE_SQL = [
    """
    ALTER POLICY platform_idempotencyrecord_actor ON platform_idempotencyrecord
    USING ((SELECT app_is_system()) OR (actor_id = (SELECT app_actor_id()) AND (SELECT app_actor_is_usable())))
    WITH CHECK ((SELECT app_is_system()) OR (actor_id = (SELECT app_actor_id()) AND (SELECT app_actor_is_usable())))
    """,
    "ALTER POLICY identity_rolegrant_holder_read ON identity_rolegrant USING (user_id = app_actor_id())",
    """
    CREATE OR REPLACE FUNCTION app_live_grants(roles text[])
    RETURNS TABLE (role text, scope_type text, scope_id uuid, include_descendants boolean)
    LANGUAGE sql STABLE SET search_path = pg_catalog, public AS $$
        SELECT g.role, g.scope_type, g.scope_id, g.include_descendants
        FROM identity_rolegrant g
        JOIN identity_appuser u ON u.id = g.user_id
        WHERE g.user_id = app_actor_id()
          AND u.is_active
          AND u.deactivated_at IS NULL
          AND NOT u.recovery_pending
          AND g.revoked_at IS NULL
          AND g.valid_from <= statement_timestamp()
          AND (g.valid_until IS NULL OR g.valid_until > statement_timestamp())
          AND g.role = ANY (roles)
    $$
    """,
    f"DROP FUNCTION IF EXISTS {LIVE_ROWS}",
    f"DROP FUNCTION IF EXISTS {REVISION}",
    "DROP FUNCTION IF EXISTS app_is_bootstrap_self_mode()",
    "DROP FUNCTION IF EXISTS app_active_grant_id()",
    *GRANT_READ_REVERSE,
    *ACCOUNT_READ_REVERSE,
]


def _run(schema_editor: BaseDatabaseSchemaEditor, statements: list[str]) -> None:
    if schema_editor.connection.vendor != "postgresql":
        return
    for statement in statements:
        schema_editor.execute(statement, params=None)


def forward(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    _run(schema_editor, FORWARD_SQL)


def reverse(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    _run(schema_editor, REVERSE_SQL)


class Migration(migrations.Migration):
    dependencies = [
        ("identity", "0012_committee_and_partner_scopes"),
        ("platform", "0009_idempotency_bound_to_access"),
    ]

    operations = [migrations.RunPython(forward, reverse)]

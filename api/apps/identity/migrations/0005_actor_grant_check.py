"""The grant checks row-level security policies use.

Policies cannot use app.actor_role, which is empty for signed-in users, so they ask which live grants the
actor holds. For list tables, evaluate the set forms once per statement and keep the scope index usable:

    (SELECT app_is_system()) OR (SELECT app_has_org_grant(ARRAY['...']))
    OR scope_id = ANY ((SELECT app_granted_scope_ids('SCHOOL', ARRAY['...'])))

app_has_grant(kind, id, roles) is the single-scope form; it is evaluated per row, so keep it out of list
policies, and app_has_role(roles) asks whether the actor
holds a live grant with one of the roles in any scope, the check before an ownership rule. The rules match GrantFacts.is_live and covers in
the policy evaluator, and a test compares the two. They are coarse row filters only: sensitivity tiers,
safeguarding, conflicts, separation of duties and ownership stay with the service's authorize() call, and
a grant naming its scope by label alone never counts. A grant is judged live at the statement's time, as the
evaluator judges it at the request's time. The functions run with the caller's rights, so they see only
the actor's own account and grants.
"""

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

FORWARD_SQL = [
    # The one statement of what makes a grant count: live, unrevoked, on an active account with no
    # recovery pending, and with one of the given roles.
    """
    CREATE OR REPLACE FUNCTION app_live_grants(roles text[])
    RETURNS TABLE (role text, scope_type text, scope_id uuid, include_descendants boolean)
    LANGUAGE sql STABLE
    SET search_path = pg_catalog, public
    AS $$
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
    # The scope registry is readable only in system context. This reads retreat ids under the given
    # events in system context for one query and puts the caller's setting back, so policies can follow
    # an event grant to its retreats without opening the registry to every actor.
    """
    CREATE OR REPLACE FUNCTION app_retreats_under(target_kind text, event_ids uuid[])
    RETURNS uuid[]
    LANGUAGE plpgsql STABLE
    SET search_path = pg_catalog, public
    AS $$
    DECLARE
        caller_system text := COALESCE(current_setting('app.is_system', true), '');
        found uuid[];
    BEGIN
        IF target_kind NOT IN ('RETREAT_DAY', 'RETREAT_SESSION') OR cardinality(event_ids) = 0 THEN
            RETURN '{}'::uuid[];
        END IF;
        PERFORM set_config('app.is_system', 'on', true);
        SELECT COALESCE(array_agg(n.id), '{}'::uuid[]) INTO found
        FROM identity_scopenode n
        WHERE n.kind = target_kind AND n.parent_id = ANY (event_ids);
        PERFORM set_config('app.is_system', caller_system, true);
        RETURN found;
    END;
    $$
    """,
    """
    CREATE OR REPLACE FUNCTION app_has_role(roles text[])
    RETURNS boolean
    LANGUAGE sql STABLE
    SET search_path = pg_catalog, public
    AS $$
        SELECT EXISTS (SELECT 1 FROM app_live_grants(roles))
    $$
    """,
    """
    CREATE OR REPLACE FUNCTION app_has_org_grant(roles text[])
    RETURNS boolean
    LANGUAGE sql STABLE
    SET search_path = pg_catalog, public
    AS $$
        SELECT EXISTS (
            SELECT 1 FROM app_live_grants(roles) g
            WHERE g.scope_type = 'ORGANIZATION' AND g.role NOT IN ('Graduate', 'School representative')
        )
    $$
    """,
    """
    CREATE OR REPLACE FUNCTION app_granted_scope_ids(target_kind text, roles text[])
    RETURNS uuid[]
    LANGUAGE sql STABLE
    SET search_path = pg_catalog, public
    AS $$
        SELECT COALESCE(array_agg(DISTINCT covered.id), '{}'::uuid[])
        FROM (
            SELECT g.scope_id AS id FROM app_live_grants(roles) g
            WHERE g.scope_type = target_kind AND g.scope_id IS NOT NULL
            UNION
            SELECT unnest(app_retreats_under(
                target_kind,
                ARRAY(
                    SELECT g.scope_id FROM app_live_grants(roles) g
                    WHERE g.scope_type = 'EVENT' AND g.include_descendants AND g.scope_id IS NOT NULL
                )
            ))
        ) covered
    $$
    """,
    """
    CREATE OR REPLACE FUNCTION app_has_grant(target_kind text, target_id uuid, roles text[])
    RETURNS boolean
    LANGUAGE sql STABLE
    SET search_path = pg_catalog, public
    AS $$
        SELECT app_has_org_grant(roles)
            OR (target_id IS NOT NULL AND target_id = ANY (app_granted_scope_ids(target_kind, roles)))
    $$
    """,
]
REVERSE_SQL = [
    "DROP FUNCTION IF EXISTS app_has_grant(text, uuid, text[])",
    "DROP FUNCTION IF EXISTS app_granted_scope_ids(text, text[])",
    "DROP FUNCTION IF EXISTS app_has_org_grant(text[])",
    "DROP FUNCTION IF EXISTS app_has_role(text[])",
    "DROP FUNCTION IF EXISTS app_retreats_under(text, uuid[])",
    "DROP FUNCTION IF EXISTS app_live_grants(text[])",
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
        ("identity", "0004_access_requests_and_scope_registry"),
        ("platform", "0002_rls_worm_and_cache"),
    ]

    operations = [migrations.RunPython(forward, reverse)]

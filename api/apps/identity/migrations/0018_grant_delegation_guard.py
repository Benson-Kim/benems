"""Nobody gives access they do not have the authority to give, whichever code writes the row.

The rules of ``services.grants`` are repeated here for the two things that must never depend on one service being
right: who may approve a grant, and that safeguarding clearance takes two custodians. They stop a mistake in the
server's own code, not someone who can run any statement as the server. Row-level security learns two
lookups beside them: whether the chosen grant clears a safeguarding committee, and which single records a guest's
grant is pinned to.
"""

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from apps.identity.migrations import _account_guard
from apps.platform.db.guards import guard_sql, refuse_if_sql
from apps.platform.db.row_policies import owner_reads_sql, restrict_function_sql, secure_table

APPROVAL = "identity_safeguardingappointmentapproval"
CLEARANCE = "app_has_safeguarding_clearance(uuid)"
PIN = "app_has_resource_pin(text, uuid, boolean)"
# The same lock as services.locking.lock_admin_roster.
ADMIN_ROSTER_LOCK = 7_150_301_002

GUARD = """
    clears := NEW.has_safeguarding_grant OR NEW.role = 'Safeguarding focal point';
    IF TG_OP = 'UPDATE' THEN
        PERFORM identity_refuse_if(
            ROW(NEW.user_id, NEW.role, NEW.scope_type, NEW.approved_by_id)
                IS DISTINCT FROM ROW(OLD.user_id, OLD.role, OLD.scope_type, OLD.approved_by_id),
            'access never changes hands, role or place');
        -- Access given by name is pointed at the record of that name once there is one.
        PERFORM identity_refuse_if(
            NEW.scope_id IS DISTINCT FROM OLD.scope_id AND (OLD.scope_id IS NOT NULL OR NOT EXISTS (
                SELECT 1 FROM identity_scopenode n
                WHERE n.id = NEW.scope_id AND n.kind = NEW.scope_type
                  AND (n.name_key = OLD.scope_key OR upper(n.name) = upper(OLD.scope_ref)))),
            'access never changes hands, role or place');
        PERFORM identity_refuse_if(
            NEW.has_safeguarding_grant AND NOT OLD.has_safeguarding_grant,
            'safeguarding clearance is never added to access already given');
        PERFORM identity_refuse_if(
            OLD.is_resource_pinned AND NOT NEW.is_resource_pinned, 'a guest is never given the whole scope');
        PERFORM identity_refuse_if(
            OLD.revoked_at IS NOT NULL AND NEW.revoked_at IS NULL, 'withdrawn access stays withdrawn');
    ELSIF NEW.approved_by_id IS NULL THEN
        -- Waits for a change to the administrators to finish. Nothing else takes this lock here, because a grant
        -- is written long after the point where the roster must be locked.
        PERFORM pg_advisory_xact_lock(@ADMIN_ROSTER_LOCK@);
        PERFORM identity_refuse_if(
            caller_system <> 'on' OR COALESCE(current_setting('app.bootstrap_grant', true), '') <> 'on',
            'someone approves every access');
    ELSE
        PERFORM identity_refuse_if(NEW.approved_by_id = NEW.user_id, 'nobody approves their own access');
        PERFORM identity_refuse_if(
            clears AND NOT EXISTS (
                SELECT 1 FROM identity_safeguardingappointmentapproval a
                WHERE a.target_user_id = NEW.user_id
                  AND a.scope_type = NEW.scope_type
                  AND a.scope_id IS NOT DISTINCT FROM NEW.scope_id
                  AND a.clearance_code = CASE
                      WHEN NEW.role = 'Safeguarding focal point' THEN 'focal_point' ELSE 'added_clearance' END
                  AND a.status = 'approved'
                  AND a.expires_at > statement_timestamp()
                  AND NEW.approved_by_id IN (a.proposed_by_id, a.approved_by_id)),
            'safeguarding access needs an appointment two custodians agreed');
        SELECT n.parent_id INTO parent_scope FROM identity_scopenode n WHERE n.id = NEW.scope_id;
        SELECT count(*) AS grants, bool_or(g.valid_until IS NULL) AS lasting, max(g.valid_until) AS until
        INTO authority
        FROM identity_rolegrant g JOIN identity_appuser u ON u.id = g.user_id
        WHERE g.user_id = NEW.approved_by_id
          AND u.is_active AND u.deactivated_at IS NULL AND NOT u.recovery_pending
          AND g.revoked_at IS NULL
          AND g.valid_from <= statement_timestamp()
          AND (g.valid_until IS NULL OR g.valid_until > statement_timestamp())
          AND NOT g.is_resource_pinned
          AND CASE
              WHEN NEW.role IN (
                  'System Admin', 'Access administrator', 'Technical operator', 'Safeguarding focal point')
              THEN g.role = 'System Admin' AND g.scope_type = 'ORGANIZATION'
              WHEN g.role IN ('System Admin', 'Access administrator')
              THEN g.scope_type = 'ORGANIZATION' OR (
                  (g.include_descendants OR NOT NEW.include_descendants) AND (
                      (g.scope_type = NEW.scope_type AND g.scope_id IS NOT DISTINCT FROM NEW.scope_id
                          AND g.scope_key = NEW.scope_key)
                      OR (g.include_descendants AND g.scope_id = parent_scope)))
              ELSE NEW.role IN (
                      'Committee member', 'Committee observer', 'Finance officer', 'Finance approver',
                      'External guest')
                  AND NEW.scope_type = 'COMMITTEE' AND g.scope_type = 'COMMITTEE' AND g.scope_id = NEW.scope_id
                  AND NOT clears AND NOT NEW.include_descendants
                  AND array_position(ARRAY['standard', 'restricted', 'safeguarding'], NEW.sensitivity_tier::text)
                      <= array_position(ARRAY['standard', 'restricted', 'safeguarding'], g.sensitivity_tier::text)
                  AND EXISTS (
                      SELECT 1 FROM workspaces_committeemembership m
                      WHERE m.role_grant_id = g.id AND m.workspace_id = NEW.scope_id
                        AND m.office = 'chair' AND m.ended_at IS NULL)
              END;
        PERFORM identity_refuse_if(authority.grants = 0, 'whoever approves access holds the authority to give it');
        PERFORM identity_refuse_if(
            NOT authority.lasting AND (NEW.valid_until IS NULL OR NEW.valid_until > authority.until),
            'access never outlasts the authority of whoever gave it');
    END IF;
""".replace("@ADMIN_ROSTER_LOCK@", str(ADMIN_ROSTER_LOCK))

_CHOSEN = """
    FROM public.identity_rolegrant chosen
    CROSS JOIN LATERAL public.app_live_grant_rows(ARRAY[chosen.role::text]) g
"""
ORG_GRANT = """
    CREATE OR REPLACE FUNCTION app_has_org_grant(roles text[]) RETURNS boolean
    LANGUAGE sql STABLE SET search_path = @PATH@ AS $$
        SELECT EXISTS (
            SELECT 1 FROM app_live_grants(roles) g
            WHERE g.scope_type = 'ORGANIZATION' AND g.role NOT IN (@ROLES@)
        )
    $$
"""

APPROVAL_RULES = [secure_table(APPROVAL, []), owner_reads_sql(APPROVAL)]
FORWARD_SQL = [
    refuse_if_sql("identity_refuse_if"),
    *(statement for forward, _ in APPROVAL_RULES for statement in forward),
    *guard_sql("identity_guard_grant_delegation", "clears boolean; parent_scope uuid; authority record;", GUARD),
    "CREATE TRIGGER identity_guard_grant_delegation BEFORE INSERT OR UPDATE ON identity_rolegrant "
    "FOR EACH ROW EXECUTE FUNCTION identity_guard_grant_delegation()",
    f"""
    CREATE FUNCTION app_has_safeguarding_clearance(target_scope_id uuid DEFAULT NULL) RETURNS boolean
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
        SELECT EXISTS (
            SELECT 1 {_CHOSEN}
            LEFT JOIN public.workspaces_committeeworkspace w ON w.id = g.scope_id
            WHERE chosen.id = public.app_active_grant_id()
              AND NOT g.is_resource_pinned
              AND (g.role = 'Safeguarding focal point' OR g.has_safeguarding_grant)
              AND (g.scope_type = 'ORGANIZATION' OR (
                  g.scope_type = 'COMMITTEE'
                  AND COALESCE(w.is_safeguarding_compartment, false)
                  AND (target_scope_id IS NULL OR g.scope_id = target_scope_id)))
        )
    $$
    """,
    *restrict_function_sql(CLEARANCE, "identity_rolegrant"),
    f"""
    CREATE FUNCTION app_has_resource_pin(
        target_resource_type text, target_resource_id uuid, need_write boolean DEFAULT false
    ) RETURNS boolean
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
        SELECT EXISTS (
            SELECT 1 {_CHOSEN}
            JOIN public.workspaces_resourcepin p ON p.grant_id = g.id
            WHERE chosen.id = public.app_active_grant_id()
              AND g.is_resource_pinned
              AND p.revoked_at IS NULL
              AND p.expires_at > statement_timestamp()
              AND p.resource_type = target_resource_type
              AND p.resource_id = target_resource_id
              AND (NOT need_write OR p.access_mode = 'write')
        )
    $$
    """,
    *restrict_function_sql(PIN, "identity_rolegrant"),
    ORG_GRANT.replace("@PATH@", "pg_catalog, public, pg_temp").replace(
        "@ROLES@",
        "'Graduate', 'School representative', 'External guest', 'Committee observer', 'Guardian proxy'",
    ),
    *_account_guard.create("directory_visibility"),
]
REVERSE_SQL = [
    *_account_guard.create(),
    ORG_GRANT.replace("@PATH@", "pg_catalog, public").replace("@ROLES@", "'Graduate', 'School representative'"),
    f"DROP FUNCTION IF EXISTS {PIN}",
    f"DROP FUNCTION IF EXISTS {CLEARANCE}",
    "DROP TRIGGER IF EXISTS identity_guard_grant_delegation ON identity_rolegrant",
    "DROP FUNCTION IF EXISTS identity_guard_grant_delegation()",
    *(statement for _, reverse in reversed(APPROVAL_RULES) for statement in reverse),
    "DROP FUNCTION IF EXISTS identity_refuse_if(boolean, text)",
]


def _run(schema_editor: BaseDatabaseSchemaEditor, statements: list[str]) -> None:
    if schema_editor.connection.vendor == "postgresql":
        for statement in statements:
            schema_editor.execute(statement, params=None)


def forward(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    _run(schema_editor, FORWARD_SQL)


def reverse(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    _run(schema_editor, REVERSE_SQL)


class Migration(migrations.Migration):
    dependencies = [
        ("identity", "0017_committee_roles_and_custody"),
        ("workspaces", "0001_initial"),
    ]

    operations = [migrations.RunPython(forward, reverse)]

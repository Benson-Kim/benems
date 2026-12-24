"""Who may see team records, and which changes a member, duty or task allows, enforced by the database.

Row-level security decides who sees a row. Nobody writes with their own rights: the server's own code does, in
system context while still naming the person. The guard triggers therefore apply in system context too.

Guards and helpers read with system rights, so a row the person may not see still counts. They switch
app.is_system themselves, because these tables force row-level security on their owner as well, and they put
pg_temp last in the search path, so a temporary table can never stand in for a real one.
"""

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

MEMBER = "teams_teammember"
ROLE = "teams_teammembervolunteerrole"
DUTY = "teams_dutyassignment"
TASK = "teams_task"
COLLABORATOR = "teams_taskcollaborator"
CHANGE = "teams_taskchange"
TABLES = (MEMBER, ROLE, DUTY, TASK, COLLABORATOR, CHANGE)

# Fixed copies of the policy's role set and the domain's moves, so this migration never changes meaning; tests
# compare them.
TEAM_ROLES = (
    "System Admin",
    "Leadership coordinator",
    "Event coordinator",
    "Mission coordinator",
    "Retreat coordinator",
    "Access administrator",
)
# Everyone who works on events, including those who run nothing: they see the current work of their events.
TASK_STAFF_ROLES = (*TEAM_ROLES, "US board liaison", "Selected graduate facilitator", "Mission team member")
MOVES = (
    ("TODO", "IN_PROGRESS"),
    ("TODO", "BLOCKED"),
    ("TODO", "DONE"),
    ("TODO", "CANCELLED"),
    ("IN_PROGRESS", "BLOCKED"),
    ("IN_PROGRESS", "DONE"),
    ("IN_PROGRESS", "CANCELLED"),
    ("BLOCKED", "IN_PROGRESS"),
    ("BLOCKED", "CANCELLED"),
    ("DONE", "TODO"),
    ("CANCELLED", "TODO"),
)
MOVES_WITH_REASON = tuple(move for move in MOVES if move[1] in {"BLOCKED", "CANCELLED", "TODO"})
LEGAL_MOVES = ", ".join(f"('{source}', '{target}')" for source, target in MOVES)
EXPLAINED_MOVES = ", ".join(f"('{source}', '{target}')" for source, target in MOVES_WITH_REASON)


def _roles(names: tuple[str, ...]) -> str:
    return "ARRAY[" + ", ".join(f"'{name}'" for name in names) + "]"


# Each of these is looked up once for the statement, not once for each row.
SYSTEM = "(SELECT app_is_system())"
ACTOR = "(SELECT app_actor_id())"
OWN_MEMBER = "(SELECT teams_actor_team_member_id())"
ORG_TEAM = f"(SELECT app_has_org_grant({_roles(TEAM_ROLES)}))"
ORG_STAFF = f"(SELECT app_has_org_grant({_roles(TASK_STAFF_ROLES)}))"


def _granted(kind: str, roles: tuple[str, ...]) -> str:
    return f"ANY ((SELECT app_granted_scope_ids('{kind}', {_roles(roles)}))::uuid[])"


def _task_in_scope(roles: tuple[str, ...]) -> str:
    """A task of a retreat session belongs to that session: access to the event alone does not open it."""
    return (
        f"(session_scope_id IS NULL AND event_scope_id = {_granted('EVENT', roles)}) "
        f"OR session_scope_id = {_granted('RETREAT_SESSION', roles)}"
    )


# (table, policy, command, condition)
POLICIES = [
    *(
        (table, f"system_{command.lower()}", command, SYSTEM)
        for table in TABLES
        for command in ("SELECT", "INSERT", "UPDATE", "DELETE")
    ),
    (MEMBER, "team_read", "SELECT", ORG_TEAM),
    (MEMBER, "staff_read", "SELECT", f"archived_at IS NULL AND (SELECT app_has_role({_roles(TASK_STAFF_ROLES)}))"),
    (
        MEMBER,
        "own_read",
        "SELECT",
        f"archived_at IS NULL AND user_id = {ACTOR} AND (SELECT teams_actor_is_usable())",
    ),
    # Follows the member's own policies.
    (ROLE, "member_read", "SELECT", "EXISTS (SELECT 1 FROM teams_teammember m WHERE m.id = member_id)"),
    (DUTY, "team_read", "SELECT", ORG_TEAM),
    (
        DUTY,
        "scoped_read",
        "SELECT",
        f"(scope_type = 'EVENT' AND scope_id = {_granted('EVENT', TEAM_ROLES)}) "
        f"OR (scope_type = 'SCHOOL' AND scope_id = {_granted('SCHOOL', TEAM_ROLES)})",
    ),
    (DUTY, "own_read", "SELECT", f"member_id = {OWN_MEMBER}"),
    (TASK, "team_read", "SELECT", f"{ORG_TEAM} OR {_task_in_scope(TEAM_ROLES)}"),
    (TASK, "staff_read", "SELECT", f"archived_at IS NULL AND ({ORG_STAFF} OR {_task_in_scope(TASK_STAFF_ROLES)})"),
    (
        TASK,
        "participant_read",
        "SELECT",
        f"archived_at IS NULL AND (owner_id = {OWN_MEMBER} "
        "OR id = ANY ((SELECT teams_actor_collaborator_task_ids())::uuid[]))",
    ),
    # Both follow the task's own policies.
    *(
        (table, "task_read", "SELECT", "EXISTS (SELECT 1 FROM teams_task t WHERE t.id = task_id)")
        for table in (COLLABORATOR, CHANGE)
    ),
]

# (table, constraint, columns); each points at the registry's (id, kind)
SCOPE_KEYS = [
    (DUTY, "scope_registered", "scope_id, scope_type"),
    (TASK, "event_registered", "event_scope_id, event_scope_kind"),
    (TASK, "session_registered", "session_scope_id, session_scope_kind"),
]


def _reading_helper(name: str, returns: str, query: str) -> str:
    """A zero-argument lookup that reads with system rights and hands the caller's setting back."""
    return f"""
    CREATE OR REPLACE FUNCTION {name}() RETURNS {returns}
    LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    DECLARE
        caller_system text := COALESCE(current_setting('app.is_system', true), '');
        found {returns};
    BEGIN
        PERFORM set_config('app.is_system', 'on', true);
        {query}
        PERFORM set_config('app.is_system', caller_system, true);
        RETURN found;
    END;
    $$
    """


HELPERS = [
    _reading_helper(
        "teams_actor_is_usable",
        "boolean",
        """
        SELECT EXISTS (
            SELECT 1 FROM identity_appuser u
            WHERE u.id = app_actor_id() AND u.is_active AND u.deactivated_at IS NULL AND NOT u.recovery_pending
        ) INTO found;
        """,
    ),
    _reading_helper(
        "teams_actor_team_member_id",
        "uuid",
        """
        SELECT m.id INTO found FROM teams_teammember m
        WHERE m.user_id = app_actor_id() AND m.archived_at IS NULL AND teams_actor_is_usable();
        """,
    ),
    _reading_helper(
        "teams_actor_collaborator_task_ids",
        "uuid[]",
        """
        SELECT ARRAY(
            SELECT c.task_id FROM teams_taskcollaborator c WHERE c.member_id = teams_actor_team_member_id()
        ) INTO found;
        """,
    ),
    """
    CREATE OR REPLACE FUNCTION teams_refuse_if(broken boolean, rule text) RETURNS void
    LANGUAGE plpgsql IMMUTABLE SET search_path = pg_catalog, public, pg_temp AS $$
    BEGIN
        IF COALESCE(broken, true) THEN
            RAISE EXCEPTION '%', rule USING ERRCODE = '42501';
        END IF;
    END;
    $$
    """,
]
HELPER_SIGNATURES = (
    "teams_refuse_if(boolean, text)",
    "teams_actor_collaborator_task_ids()",
    "teams_actor_team_member_id()",
    "teams_actor_is_usable()",
)

# The account row is locked, so an account closed at the same moment is seen here or waits.
GUARD_MEMBER = """
    IF NEW.user_id IS NOT NULL AND (TG_OP = 'INSERT' OR NEW.user_id IS DISTINCT FROM OLD.user_id) THEN
        PERFORM teams_refuse_if(NEW.archived_at IS NOT NULL, 'an archived member takes no account');
        SELECT u.is_active AND u.deactivated_at IS NULL AND NOT u.recovery_pending INTO usable
        FROM identity_appuser u WHERE u.id = NEW.user_id FOR SHARE;
        PERFORM teams_refuse_if(usable IS NOT TRUE, 'only an account that can sign in is linked');
    END IF;
"""

GUARD_MEMBER_DELETE = """
    PERFORM teams_refuse_if(
        OLD.archived_at IS NULL OR OLD.user_id IS NOT NULL,
        'only an archived member without an account is deleted');
"""

GUARD_DUTY = """
    IF TG_OP = 'UPDATE' THEN
        PERFORM teams_refuse_if(OLD.handover_to_member_id IS NOT NULL, 'a duty that was handed over is final');
        PERFORM teams_refuse_if(
            (NEW.member_id, NEW.duty) IS DISTINCT FROM (OLD.member_id, OLD.duty),
            'a duty keeps its holder and its kind');
    ELSE
        SELECT m.archived_at IS NULL INTO is_current FROM teams_teammember m WHERE m.id = NEW.member_id FOR SHARE;
        PERFORM teams_refuse_if(is_current IS NOT TRUE, 'an archived member takes no duty');
    END IF;
    IF NEW.handover_to_member_id IS NOT NULL THEN
        SELECT m.archived_at IS NULL INTO is_current
        FROM teams_teammember m WHERE m.id = NEW.handover_to_member_id FOR SHARE;
        PERFORM teams_refuse_if(is_current IS NOT TRUE, 'an archived member takes no duty');
    END IF;
"""

GUARD_TASK = """
    IF TG_OP = 'INSERT' THEN
        PERFORM teams_refuse_if(
            NEW.state <> 'TODO' OR NEW.archived_at IS NOT NULL OR NEW.version <> 1, 'a task starts out to do');
    ELSE
        content := ARRAY['title', 'description', 'archive_reason', 'graduate_id'];
        -- Erasing a person may blank what was written on a task and unlink the graduate it is about, whatever state
        -- it is in, and nothing else.
        IF caller_system = 'on'
            AND to_jsonb(NEW) - content = to_jsonb(OLD) - content
            AND NEW.title IN (OLD.title, '[erased]')
            AND NEW.description = (CASE WHEN OLD.description = '' THEN '' ELSE '[erased]' END)
            AND NEW.archive_reason = (CASE WHEN OLD.archive_reason = '' THEN '' ELSE '[erased]' END)
            AND (NEW.graduate_id IS NULL OR NEW.graduate_id = OLD.graduate_id)
        THEN
            PERFORM set_config('app.is_system', caller_system, true);
            RETURN NEW;
        END IF;
        PERFORM teams_refuse_if(NEW.version <> OLD.version + 1, 'every change to a task counts its version up');
        bookkeeping := ARRAY['version', 'updated_at', 'updated_by_id'];
        IF (NEW.archived_at IS NULL) <> (OLD.archived_at IS NULL) THEN
            bookkeeping := bookkeeping || ARRAY['archived_at', 'archive_reason'];
            PERFORM teams_refuse_if(
                to_jsonb(NEW) - bookkeeping <> to_jsonb(OLD) - bookkeeping, 'archiving a task changes nothing else');
        ELSE
            PERFORM teams_refuse_if(OLD.archived_at IS NOT NULL, 'an archived task does not change');
            PERFORM teams_refuse_if(NEW.created_at <> OLD.created_at, 'a task keeps the day it was made');
            IF NEW.state <> OLD.state THEN
                PERFORM teams_refuse_if(
                    (OLD.state, NEW.state) NOT IN (LEGAL_MOVES), 'a task cannot take that step');
                bookkeeping := bookkeeping || ARRAY['state', 'completed_at'];
                PERFORM teams_refuse_if(
                    to_jsonb(NEW) - bookkeeping <> to_jsonb(OLD) - bookkeeping, 'moving a task changes nothing else');
            ELSE
                PERFORM teams_refuse_if(OLD.state IN ('DONE', 'CANCELLED'), 'a closed task does not change');
            END IF;
        END IF;
    END IF;
    IF NEW.session_scope_id IS NOT NULL AND (
        TG_OP = 'INSERT'
        OR (NEW.session_scope_id, NEW.event_scope_id) IS DISTINCT FROM (OLD.session_scope_id, OLD.event_scope_id)
    ) THEN
        PERFORM teams_refuse_if(
            NOT EXISTS (SELECT 1 FROM identity_scopenode n
                        WHERE n.id = NEW.session_scope_id AND n.parent_id = NEW.event_scope_id),
            'a retreat session belongs to the event of its task');
    END IF;
    IF TG_OP = 'INSERT' OR NEW.owner_id <> OLD.owner_id THEN
        SELECT m.archived_at IS NULL INTO is_current FROM teams_teammember m WHERE m.id = NEW.owner_id FOR SHARE;
        PERFORM teams_refuse_if(is_current IS NOT TRUE, 'an archived member takes no task');
        PERFORM teams_refuse_if(
            EXISTS (SELECT 1 FROM teams_taskcollaborator c WHERE c.task_id = NEW.id AND c.member_id = NEW.owner_id),
            'the owner of a task is not also a collaborator');
    END IF;
""".replace("LEGAL_MOVES", LEGAL_MOVES)

# The task row is locked, so it cannot be closed or given to the same person at the same moment. The last day on
# the team is a calendar day where the organization works.
GUARD_COLLABORATOR = """
    SELECT t.owner_id, t.state, t.archived_at INTO task
    FROM teams_task t WHERE t.id = COALESCE(NEW.task_id, OLD.task_id) FOR NO KEY UPDATE;
    PERFORM teams_refuse_if(
        task.archived_at IS NOT NULL OR task.state IN ('DONE', 'CANCELLED'),
        'the people on a closed task do not change');
    IF TG_OP = 'DELETE' THEN
        PERFORM set_config('app.is_system', caller_system, true);
        RETURN OLD;
    END IF;
    PERFORM teams_refuse_if(NEW.member_id = task.owner_id, 'the owner of a task is not also a collaborator');
    SELECT m.archived_at IS NULL AND COALESCE(
        m.active_until >= (statement_timestamp() AT TIME ZONE 'Africa/Nairobi')::date, true) INTO is_current
    FROM teams_teammember m WHERE m.id = NEW.member_id FOR SHARE;
    PERFORM teams_refuse_if(is_current IS NOT TRUE, 'only a current member joins a task');
"""

GUARD_CHANGE = """
    PERFORM teams_refuse_if(
        NEW.actor_user_id IS DISTINCT FROM app_actor_id(), 'a record names the person who made it');
    SELECT t.owner_id::text AS owner, t.state, t.updated_at INTO task
    FROM teams_task t WHERE t.id = NEW.task_id FOR NO KEY UPDATE;
    PERFORM teams_refuse_if(
        NEW.occurred_at IS DISTINCT FROM task.updated_at, 'task history is written with the change it describes');
    CASE NEW.kind
        WHEN 'CREATED' THEN
            PERFORM teams_refuse_if(
                (NEW.from_value, NEW.to_value, NEW.reason) IS DISTINCT FROM ('', task.owner, '')
                OR EXISTS (SELECT 1 FROM teams_taskchange c WHERE c.task_id = NEW.task_id),
                'a task is created once, for its first owner');
        WHEN 'ASSIGNED' THEN
            PERFORM teams_refuse_if(
                (NEW.to_value, NEW.reason) IS DISTINCT FROM (task.owner, '') OR NEW.from_value IN ('', NEW.to_value),
                'a task is assigned from one owner to the next');
        ELSE
            PERFORM teams_refuse_if(
                NEW.kind <> 'TRANSITION' OR NEW.to_value <> task.state
                OR (NEW.from_value, NEW.to_value) NOT IN (LEGAL_MOVES),
                'task history follows the task step by step');
            PERFORM teams_refuse_if(
                (NEW.from_value, NEW.to_value) IN (EXPLAINED_MOVES) AND btrim(NEW.reason, E' \\t\\r\\n') = '',
                'blocking, cancelling or reopening a task needs a reason');
    END CASE;
""".replace("LEGAL_MOVES", LEGAL_MOVES).replace("EXPLAINED_MOVES", EXPLAINED_MOVES)

# History is only ever blanked, once, when a person is erased.
GUARD_CHANGE_UPDATE = """
    PERFORM teams_refuse_if(
        caller_system <> 'on'
        OR to_jsonb(NEW) - 'reason' <> to_jsonb(OLD) - 'reason'
        OR OLD.reason IN ('', '[erased]') OR NEW.reason <> '[erased]',
        'teams_taskchange is append-only');
"""

CHECK_CHANGE_RECORDED = """
    PERFORM teams_refuse_if(
        TG_OP = 'INSERT' AND NOT EXISTS (
            SELECT 1 FROM teams_taskchange c
            WHERE c.task_id = NEW.id AND c.kind = 'CREATED' AND c.to_value = NEW.owner_id::text),
        'a new task starts its history');
    IF TG_OP = 'UPDATE' THEN
        PERFORM teams_refuse_if(
            NEW.state <> OLD.state AND NOT EXISTS (
                SELECT 1 FROM teams_taskchange c
                WHERE c.task_id = NEW.id AND c.kind = 'TRANSITION' AND c.occurred_at = NEW.updated_at
                  AND (c.from_value, c.to_value) = (OLD.state, NEW.state)),
            'moving a task is recorded in its history');
        PERFORM teams_refuse_if(
            NEW.owner_id <> OLD.owner_id AND NOT EXISTS (
                SELECT 1 FROM teams_taskchange c
                WHERE c.task_id = NEW.id AND c.kind = 'ASSIGNED' AND c.occurred_at = NEW.updated_at
                  AND (c.from_value, c.to_value) = (OLD.owner_id::text, NEW.owner_id::text)),
            'giving a task to someone else is recorded in its history');
    END IF;
"""

# (table, trigger and function, events, variables, body)
GUARDS = [
    (MEMBER, "teams_guard_teammember", "INSERT OR UPDATE", "usable boolean;", GUARD_MEMBER),
    (MEMBER, "teams_guard_teammember_delete", "DELETE", "", GUARD_MEMBER_DELETE),
    (DUTY, "teams_guard_dutyassignment", "INSERT OR UPDATE", "is_current boolean;", GUARD_DUTY),
    (
        TASK,
        "teams_guard_task",
        "INSERT OR UPDATE",
        "is_current boolean; content text[]; bookkeeping text[];",
        GUARD_TASK,
    ),
    (
        COLLABORATOR,
        "teams_guard_taskcollaborator",
        "INSERT OR UPDATE OR DELETE",
        "task record; is_current boolean;",
        GUARD_COLLABORATOR,
    ),
    (CHANGE, "teams_guard_taskchange", "INSERT", "task record;", GUARD_CHANGE),
    (CHANGE, "teams_taskchange_append_only", "UPDATE", "", GUARD_CHANGE_UPDATE),
]
CHECK_RECORDED = "teams_check_task_change_recorded"
# (table, trigger, event, level); the test setup finds the TRUNCATE ones by their suffix.
REFUSALS = [
    (DUTY, "teams_dutyassignment_no_delete", "DELETE", "ROW"),
    (DUTY, "teams_dutyassignment_no_truncate", "TRUNCATE", "STATEMENT"),
    (TASK, "teams_task_no_delete", "DELETE", "ROW"),
    (CHANGE, "teams_taskchange_no_delete", "DELETE", "ROW"),
    (CHANGE, "teams_taskchange_no_truncate", "TRUNCATE", "STATEMENT"),
]


def _guard(name: str, variables: str, body: str) -> str:
    """A trigger function that reads with system rights and hands the caller's setting back."""
    return f"""
    CREATE OR REPLACE FUNCTION {name}() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    DECLARE
        caller_system text := COALESCE(current_setting('app.is_system', true), '');
        {variables}
    BEGIN
        PERFORM set_config('app.is_system', 'on', true);
        {body}
        PERFORM set_config('app.is_system', caller_system, true);
        IF TG_OP = 'DELETE' THEN
            RETURN OLD;
        END IF;
        RETURN NEW;
    END;
    $$
    """


def _policy(table: str, name: str, command: str, condition: str) -> str:
    clauses = {
        "SELECT": f"USING ({condition})",
        "INSERT": f"WITH CHECK ({condition})",
        "UPDATE": f"USING ({condition}) WITH CHECK ({condition})",
        "DELETE": f"USING ({condition})",
    }
    return f"CREATE POLICY {table}_{name} ON {table} FOR {command} {clauses[command]}"


FORWARD_SQL = [
    *HELPERS,
    *(
        f"ALTER TABLE {table} ADD CONSTRAINT {table}_{name} FOREIGN KEY ({columns}) "
        "REFERENCES identity_scopenode (id, kind) ON DELETE RESTRICT NOT DEFERRABLE"
        for table, name, columns in SCOPE_KEYS
    ),
    *(_guard(name, variables, body) for _, name, _, variables, body in GUARDS),
    *(
        f"CREATE OR REPLACE TRIGGER {name} BEFORE {events} ON {table} FOR EACH ROW EXECUTE FUNCTION {name}()"
        for table, name, events, _, _ in GUARDS
    ),
    _guard(CHECK_RECORDED, "", CHECK_CHANGE_RECORDED),
    f"CREATE CONSTRAINT TRIGGER {CHECK_RECORDED} AFTER INSERT OR UPDATE ON {TASK} "
    f"DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION {CHECK_RECORDED}()",
    *(
        f"CREATE OR REPLACE TRIGGER {name} BEFORE {event} ON {table} FOR EACH {level} "
        "EXECUTE FUNCTION app_refuse_change()"
        for table, name, event, level in REFUSALS
    ),
    *(_policy(*policy) for policy in POLICIES),
    *(f"ALTER TABLE {table} {mode} ROW LEVEL SECURITY" for table in TABLES for mode in ("ENABLE", "FORCE")),
]
REVERSE_SQL = [
    *(f"ALTER TABLE {table} {mode} ROW LEVEL SECURITY" for table in TABLES for mode in ("NO FORCE", "DISABLE")),
    *(f"DROP POLICY IF EXISTS {table}_{name} ON {table}" for table, name, _, _ in POLICIES),
    *(f"DROP TRIGGER IF EXISTS {name} ON {table}" for table, name, _, _ in REFUSALS),
    f"DROP TRIGGER IF EXISTS {CHECK_RECORDED} ON {TASK}",
    f"DROP FUNCTION IF EXISTS {CHECK_RECORDED}()",
    *(f"DROP TRIGGER IF EXISTS {name} ON {table}" for table, name, _, _, _ in GUARDS),
    *(f"DROP FUNCTION IF EXISTS {name}()" for _, name, _, _, _ in GUARDS),
    *(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {table}_{name}" for table, name, _ in SCOPE_KEYS),
    *(f"DROP FUNCTION IF EXISTS {signature}" for signature in HELPER_SIGNATURES),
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
        ("teams", "0001_initial"),
        ("identity", "0008_grants_scheduled_ahead"),
        ("platform", "0008_restore_control_copies"),
    ]

    operations = [migrations.RunPython(forward, reverse)]

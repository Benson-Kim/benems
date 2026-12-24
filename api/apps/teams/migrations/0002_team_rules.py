"""Row-level security for team tables, the registered-event key on tasks, and append-only task history."""

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from apps.platform.db.append_only import append_only_sql
from apps.platform.db.row_policies import (
    IS_ACTOR,
    Policy,
    covers_scope,
    holds_any,
    holds_org_wide,
    owner_adds_sql,
    owner_reads_sql,
    restrict_function_sql,
    role_array,
    secure_table,
)

# Fixed copies of the role sets, so this migration behaves the same if the policy changes; a test compares them.
MANAGERS = (
    "System Admin",
    "Leadership coordinator",
    "Event coordinator",
    "Mission coordinator",
    "Retreat coordinator",
    "Access administrator",
)
ACCOUNT_LINKERS = ("Access administrator", "System Admin")
MEMBER_DELETERS = ("System Admin",)
EVERY_ROLE = (
    "Leadership coordinator",
    "Records steward",
    "Scholarship coordinator",
    "Scholarship reviewer",
    "Scholarship approver",
    "School liaison",
    "Event coordinator",
    "Mentor or survey coordinator",
    "Content editor",
    "Content approver",
    "Access administrator",
    "Technical operator",
    "Mission coordinator",
    "US board liaison",
    "Retreat coordinator",
    "Selected graduate facilitator",
    "Safeguarding focal point",
    "System Admin",
    "Mission team member",
    "School representative",
    "Graduate",
)

# Each legal move as (from, to), and the ones that need a reason; a test compares them with the domain's moves.
MOVES = (
    ("TODO", "IN_PROGRESS"),
    ("BLOCKED", "IN_PROGRESS"),
    ("TODO", "BLOCKED"),
    ("IN_PROGRESS", "BLOCKED"),
    ("TODO", "DONE"),
    ("IN_PROGRESS", "DONE"),
    ("TODO", "CANCELLED"),
    ("IN_PROGRESS", "CANCELLED"),
    ("BLOCKED", "CANCELLED"),
    ("DONE", "TODO"),
    ("CANCELLED", "TODO"),
)
MOVES_WITH_REASON = tuple(move for move in MOVES if move[1] in {"BLOCKED", "CANCELLED", "TODO"})


def _pairs(moves: tuple[tuple[str, str], ...]) -> str:
    return ", ".join(f"('{source}', '{target}')" for source, target in moves)


NAMED_IN_HISTORY = (
    "EXISTS (SELECT 1 FROM teams_taskchange h "
    "WHERE h.kind IN ('CREATED', 'ASSIGNED') AND @ROW@.id::text IN (h.from_value, h.to_value))"
)
MANAGES_TASK = covers_scope("EVENT", "event_id", MANAGERS)
SEES_TASK = (
    f"({MANAGES_TASK} OR ({covers_scope('EVENT', 'event_id', EVERY_ROLE)} AND teams_actor_takes_part(id, owner_id)))"
)
TASK_VISIBLE = "EXISTS (SELECT 1 FROM teams_task t WHERE t.id = task_id)"
MANAGES_ITS_TASK = "EXISTS (SELECT 1 FROM teams_task t WHERE t.id = task_id AND @MANAGES)".replace(
    "@MANAGES", covers_scope("EVENT", "t.event_id", MANAGERS)
)

TABLES = (
    secure_table(
        "teams_teammember",
        [
            Policy(
                "read",
                "SELECT",
                f"user_id = {IS_ACTOR} OR {holds_org_wide(MANAGERS)} OR (archived_at IS NULL AND {holds_any(MANAGERS)})",
            ),
            Policy("insert", "INSERT", check=holds_org_wide(MANAGERS)),
            Policy("update", "UPDATE", holds_org_wide(MANAGERS), holds_org_wide(MANAGERS)),
            Policy("delete", "DELETE", holds_org_wide(MEMBER_DELETERS)),
        ],
    ),
    secure_table(
        "teams_task",
        [
            Policy("read", "SELECT", SEES_TASK),
            Policy("insert", "INSERT", check=MANAGES_TASK),
            Policy("update", "UPDATE", SEES_TASK, SEES_TASK),
        ],
        system=("SELECT", "INSERT", "UPDATE"),
    ),
    secure_table(
        "teams_taskcollaborator",
        [Policy("read", "SELECT", TASK_VISIBLE), Policy("write", "ALL", MANAGES_ITS_TASK, MANAGES_ITS_TASK)],
    ),
    # No policy lets anyone insert: the trigger on teams_task writes the history with the owner's rights.
    secure_table("teams_taskchange", [Policy("read", "SELECT", TASK_VISIBLE)], system=("SELECT",)),
)

HISTORY_FORWARD, HISTORY_REVERSE = append_only_sql("teams_taskchange")
OWNER_POLICIES = (
    owner_reads_sql("teams_taskcollaborator"),
    owner_adds_sql("teams_taskchange"),
)

FORWARD_SQL = [
    "ALTER TABLE teams_task ADD CONSTRAINT teams_task_event_registered FOREIGN KEY (event_id, event_kind) "
    "REFERENCES identity_scopenode (id, kind) ON DELETE RESTRICT NOT DEFERRABLE",
    # Runs with the owner's rights: a policy on the collaborator list that reads this table would recurse.
    # The last day on the team counts in the organization's own time zone.
    """
    CREATE OR REPLACE FUNCTION teams_actor_takes_part(target_task uuid, task_owner uuid) RETURNS boolean
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
        SELECT EXISTS (
            SELECT 1 FROM public.teams_teammember m
            WHERE m.user_id = public.app_actor_id() AND m.archived_at IS NULL
              AND (m.active_until IS NULL
                   OR m.active_until >= (statement_timestamp() AT TIME ZONE 'Africa/Nairobi')::date)
              AND (m.id = task_owner OR EXISTS (
                  SELECT 1 FROM public.teams_taskcollaborator c
                  WHERE c.task_id = target_task AND c.member_id = m.id))
        )
    $$
    """,
    *restrict_function_sql("teams_actor_takes_part(uuid, uuid)", "teams_task"),
    f"""
    CREATE OR REPLACE FUNCTION teams_manages_scope(event uuid) RETURNS boolean
    LANGUAGE sql STABLE SET search_path = pg_catalog, public AS $$
        SELECT app_is_system() OR app_has_org_grant({role_array(MANAGERS)})
            OR (event IS NOT NULL AND app_has_grant('EVENT', event, {role_array(MANAGERS)}))
    $$
    """,
    # Whoever a profile is linked to sees and moves its tasks, so linking is kept to those who manage access.
    """
    CREATE OR REPLACE FUNCTION teams_guard_member_account() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
    DECLARE
        previous text := COALESCE(current_setting('app.is_system', true), '');
        former uuid;
        usable boolean := true;
        named boolean := false;
    BEGIN
        IF TG_OP = 'UPDATE' THEN
            former := OLD.user_id;
        END IF;
        IF NEW.user_id IS NOT DISTINCT FROM former THEN
            RETURN NEW;
        END IF;
        IF app_actor_id() IS NOT NULL AND NOT app_has_org_grant(@ACCOUNT_LINKERS@) THEN
            RAISE EXCEPTION 'only an access administrator links an account' USING ERRCODE = '42501';
        END IF;
        PERFORM set_config('app.is_system', 'on', true);
        IF NEW.user_id IS NOT NULL THEN
            SELECT u.is_active AND u.deactivated_at IS NULL AND NOT u.recovery_pending INTO usable
            FROM identity_appuser u WHERE u.id = NEW.user_id FOR SHARE;
        END IF;
        IF former IS NOT NULL THEN
            named := EXISTS (SELECT 1 FROM teams_task t WHERE t.owner_id = NEW.id)
                OR EXISTS (SELECT 1 FROM teams_taskcollaborator c WHERE c.member_id = NEW.id)
                OR @NAMED_IN_HISTORY@;
        END IF;
        PERFORM set_config('app.is_system', previous, true);
        IF usable IS NOT TRUE THEN
            RAISE EXCEPTION 'the account cannot sign in' USING ERRCODE = '23514';
        END IF;
        IF named THEN
            RAISE EXCEPTION 'a profile with tasks keeps its account' USING ERRCODE = '23514';
        END IF;
        RETURN NEW;
    END;
    $$
    """.replace("@ACCOUNT_LINKERS@", role_array(ACCOUNT_LINKERS)).replace(
        "@NAMED_IN_HISTORY@", NAMED_IN_HISTORY.replace("@ROW@", "NEW")
    ),
    # The history holds profile ids as text, so no foreign key keeps the profiles it names.
    f"""
    CREATE OR REPLACE FUNCTION teams_guard_member_delete() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
    DECLARE
        previous text := COALESCE(current_setting('app.is_system', true), '');
        named boolean;
    BEGIN
        PERFORM set_config('app.is_system', 'on', true);
        named := {NAMED_IN_HISTORY.replace("@ROW@", "OLD")};
        PERFORM set_config('app.is_system', previous, true);
        IF named THEN
            RAISE EXCEPTION 'a profile named in the history of a task stays' USING ERRCODE = '23514';
        END IF;
        RETURN OLD;
    END;
    $$
    """,
    # Row-level security lets the people on a task update it; this keeps them to moving it along legally.
    f"""
    CREATE OR REPLACE FUNCTION teams_guard_task() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
    DECLARE
        edited boolean;
    BEGIN
        IF TG_OP = 'INSERT' THEN
            IF NEW.state <> 'TODO' OR NEW.state_reason <> '' THEN
                RAISE EXCEPTION 'a task starts out to do' USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END IF;
        edited := (NEW.title, NEW.description, NEW.owner_id, NEW.event_id, NEW.due, NEW.required_for_event)
            IS DISTINCT FROM
            (OLD.title, OLD.description, OLD.owner_id, OLD.event_id, OLD.due, OLD.required_for_event);
        IF edited AND NOT (teams_manages_scope(OLD.event_id) AND teams_manages_scope(NEW.event_id)) THEN
            RAISE EXCEPTION 'only whoever manages a task edits it' USING ERRCODE = '42501';
        END IF;
        IF edited AND OLD.state IN ('DONE', 'CANCELLED') THEN
            RAISE EXCEPTION 'a closed task is reopened before it is edited' USING ERRCODE = '23514';
        END IF;
        IF NEW.state = OLD.state THEN
            IF NEW.state_reason <> OLD.state_reason THEN
                RAISE EXCEPTION 'a reason belongs to a move' USING ERRCODE = '23514';
            END IF;
        ELSIF (OLD.state, NEW.state) NOT IN ({_pairs(MOVES)}) THEN
            RAISE EXCEPTION 'a task cannot move from % to %', OLD.state, NEW.state USING ERRCODE = '23514';
        ELSIF (OLD.state, NEW.state) IN ({_pairs(MOVES_WITH_REASON)}) AND btrim(NEW.state_reason) = '' THEN
            RAISE EXCEPTION 'this move needs a reason' USING ERRCODE = '23514';
        END IF;
        RETURN NEW;
    END;
    $$
    """,
    # Takes the person and the time from the server, so nobody can add an entry for a change that did not
    # happen, in someone else's name or at another time.
    """
    CREATE OR REPLACE FUNCTION teams_record_task_change() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    BEGIN
        IF TG_OP = 'INSERT' THEN
            INSERT INTO public.teams_taskchange
                (id, task_id, actor_id, kind, from_value, to_value, reason, created_at)
            VALUES (gen_random_uuid(), NEW.id, public.app_actor_id(), 'CREATED', '', NEW.owner_id::text, '',
                    clock_timestamp());
            RETURN NULL;
        END IF;
        IF NEW.owner_id <> OLD.owner_id THEN
            INSERT INTO public.teams_taskchange
                (id, task_id, actor_id, kind, from_value, to_value, reason, created_at)
            VALUES (gen_random_uuid(), NEW.id, public.app_actor_id(), 'ASSIGNED', OLD.owner_id::text,
                    NEW.owner_id::text, '', clock_timestamp());
        END IF;
        IF NEW.state <> OLD.state THEN
            INSERT INTO public.teams_taskchange
                (id, task_id, actor_id, kind, from_value, to_value, reason, created_at)
            VALUES (gen_random_uuid(), NEW.id, public.app_actor_id(), 'TRANSITION', OLD.state, NEW.state,
                    NEW.state_reason, clock_timestamp());
        END IF;
        RETURN NULL;
    END;
    $$
    """,
    "REVOKE ALL ON FUNCTION teams_record_task_change() FROM PUBLIC",
    "CREATE TRIGGER teams_member_account_guard BEFORE INSERT OR UPDATE ON teams_teammember "
    "FOR EACH ROW EXECUTE FUNCTION teams_guard_member_account()",
    "CREATE TRIGGER teams_member_delete_guard BEFORE DELETE ON teams_teammember "
    "FOR EACH ROW EXECUTE FUNCTION teams_guard_member_delete()",
    "CREATE TRIGGER teams_task_guard BEFORE INSERT OR UPDATE ON teams_task "
    "FOR EACH ROW EXECUTE FUNCTION teams_guard_task()",
    "CREATE TRIGGER teams_task_history AFTER INSERT OR UPDATE ON teams_task "
    "FOR EACH ROW EXECUTE FUNCTION teams_record_task_change()",
    *HISTORY_FORWARD,
    *(statement for forward, _ in TABLES for statement in forward),
    *(statement for forward, _ in OWNER_POLICIES for statement in forward),
]
REVERSE_SQL = [
    *(statement for _, reverse in OWNER_POLICIES for statement in reverse),
    *(statement for _, reverse in TABLES for statement in reverse),
    *HISTORY_REVERSE,
    "DROP TRIGGER IF EXISTS teams_task_history ON teams_task",
    "DROP TRIGGER IF EXISTS teams_task_guard ON teams_task",
    "DROP TRIGGER IF EXISTS teams_member_delete_guard ON teams_teammember",
    "DROP TRIGGER IF EXISTS teams_member_account_guard ON teams_teammember",
    "DROP FUNCTION IF EXISTS teams_record_task_change()",
    "DROP FUNCTION IF EXISTS teams_guard_member_delete()",
    "DROP FUNCTION IF EXISTS teams_guard_member_account()",
    "DROP FUNCTION IF EXISTS teams_guard_task()",
    "DROP FUNCTION IF EXISTS teams_manages_scope(uuid)",
    "DROP FUNCTION IF EXISTS teams_actor_takes_part(uuid, uuid)",
    "ALTER TABLE teams_task DROP CONSTRAINT IF EXISTS teams_task_event_registered",
]


def forward(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    if schema_editor.connection.vendor != "postgresql":
        return
    for statement in FORWARD_SQL:
        schema_editor.execute(statement, params=None)


def reverse(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    if schema_editor.connection.vendor != "postgresql":
        return
    for statement in REVERSE_SQL:
        schema_editor.execute(statement, params=None)


class Migration(migrations.Migration):
    dependencies = [
        ("teams", "0001_initial"),
        ("identity", "0008_scope_lookup_rights"),
        ("platform", "0005_generic_append_only_guard"),
    ]

    operations = [migrations.RunPython(forward, reverse)]

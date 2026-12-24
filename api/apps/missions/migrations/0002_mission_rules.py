"""Registered scopes, conflict-free facilitator scheduling and row-level security for mission tables.

Subtracting an interval from a time with a zone is not immutable, so an exclusion constraint cannot compute
the blocked period itself. A trigger keeps it in the ``blocked`` column, which no caller can set. Only the end
of a session is padded: padding both sessions of a pair would double the gap.
"""

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from apps.platform.db.row_policies import Policy, covers_scope, restrict_function_sql, role_array, secure_table

# Fixed copies of the role sets, so this migration behaves the same if the policy changes; a test compares them.
VIEWERS = (
    "System Admin",
    "Leadership coordinator",
    "Event coordinator",
    "Mission coordinator",
    "Retreat coordinator",
    "US board liaison",
    "Selected graduate facilitator",
    "Mission team member",
)
EDITORS = (
    "System Admin",
    "Leadership coordinator",
    "Event coordinator",
    "Mission coordinator",
    "Retreat coordinator",
)


def secured(table: str, read: str, write: str) -> tuple[list[str], list[str]]:
    policies = [
        Policy("read", "SELECT", read),
        Policy("insert", "INSERT", check=write),
        Policy("update", "UPDATE", write, write),
    ]
    return secure_table(table, policies, system=("SELECT", "INSERT", "UPDATE"))


# A grant on a retreat day or session opens the event it belongs to, and a session's grant opens its day.
EVENT_READ = (
    f"({covers_scope('EVENT', 'id', VIEWERS)} OR id = ANY ((SELECT missions_events_of_retreats("
    f"app_granted_scope_ids('RETREAT_DAY', {role_array(VIEWERS)}) "
    f"|| app_granted_scope_ids('RETREAT_SESSION', {role_array(VIEWERS)})))::uuid[]))"
)
SESSION_VISIBLE = "EXISTS (SELECT 1 FROM missions_retreatsession s WHERE s.day_id = missions_retreatday.id)"
DAY_READ = f"({covers_scope('RETREAT_DAY', 'id', VIEWERS)} OR {SESSION_VISIBLE})"
TABLES = (
    secured("missions_programmeevent", EVENT_READ, covers_scope("EVENT", "id", EDITORS)),
    secured(
        "missions_missiontrip",
        "EXISTS (SELECT 1 FROM missions_programmeevent e WHERE e.id = event_id)",
        covers_scope("EVENT", "event_id", EDITORS),
    ),
    secured("missions_retreatday", DAY_READ, covers_scope("RETREAT_DAY", "id", EDITORS)),
    secured(
        "missions_retreatsession",
        covers_scope("RETREAT_SESSION", "id", VIEWERS),
        covers_scope("RETREAT_SESSION", "id", EDITORS),
    ),
    secured(
        "missions_facilitatorassignment",
        covers_scope("RETREAT_SESSION", "session_id", VIEWERS),
        covers_scope("RETREAT_SESSION", "session_id", EDITORS),
    ),
)

KEYS = {
    "missions_event_scope_registered": (
        "missions_programmeevent",
        "FOREIGN KEY (id, scope_kind) REFERENCES identity_scopenode (id, kind)",
    ),
    "missions_day_scope_registered": (
        "missions_retreatday",
        "FOREIGN KEY (id, scope_kind) REFERENCES identity_scopenode (id, kind)",
    ),
    "missions_session_scope_registered": (
        "missions_retreatsession",
        "FOREIGN KEY (id, scope_kind) REFERENCES identity_scopenode (id, kind)",
    ),
    "missions_trip_on_mission_event": (
        "missions_missiontrip",
        "FOREIGN KEY (event_id, event_type) REFERENCES missions_programmeevent (id, type)",
    ),
    "missions_session_day_same_event": (
        "missions_retreatsession",
        "FOREIGN KEY (day_id, event_id) REFERENCES missions_retreatday (id, event_id)",
    ),
    "missions_assignment_session_same_event": (
        "missions_facilitatorassignment",
        "FOREIGN KEY (session_id, event_id) REFERENCES missions_retreatsession (id, event_id)",
    ),
}

FUNCTIONS = [
    "CREATE OR REPLACE FUNCTION missions_facilitator_buffer() RETURNS interval LANGUAGE sql IMMUTABLE "
    "SET search_path = pg_catalog, public AS $$ SELECT interval '30 minutes' $$",
    """
    CREATE OR REPLACE FUNCTION missions_events_of_retreats(retreats uuid[]) RETURNS uuid[]
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
        SELECT COALESCE(array_agg(DISTINCT n.parent_id), '{}'::uuid[])
        FROM public.identity_scopenode n WHERE n.id = ANY (retreats) AND n.parent_id IS NOT NULL
    $$
    """,
    """
    CREATE OR REPLACE FUNCTION missions_guard_retreat_scope() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
    DECLARE
        previous text := COALESCE(current_setting('app.is_system', true), '');
        registered boolean;
    BEGIN
        IF TG_OP = 'UPDATE' AND (NEW.id <> OLD.id OR NEW.event_id <> OLD.event_id
            OR to_jsonb(NEW) -> 'day_id' IS DISTINCT FROM to_jsonb(OLD) -> 'day_id') THEN
            RAISE EXCEPTION 'a retreat stays with its event and day' USING ERRCODE = '42501';
        END IF;
        PERFORM set_config('app.is_system', 'on', true);
        SELECT EXISTS (
            SELECT 1 FROM identity_scopenode n WHERE n.id = NEW.id AND n.parent_id = NEW.event_id
        ) INTO registered;
        PERFORM set_config('app.is_system', previous, true);
        IF NOT registered THEN
            RAISE EXCEPTION 'the retreat is registered under another event' USING ERRCODE = '23514';
        END IF;
        RETURN NEW;
    END;
    $$
    """,
    # Lock order: event, day, session, facilitator, as in the services. A session never changes its day, so
    # reading which day it is on needs no lock. Two inserts that overlap would otherwise wait for each other
    # inside the exclusion constraint.
    """
    CREATE OR REPLACE FUNCTION missions_set_blocked_period() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
    DECLARE
        previous text := COALESCE(current_setting('app.is_system', true), '');
        ev record;
        ses record;
        day uuid;
        day_state text;
    BEGIN
        IF TG_OP = 'UPDATE' THEN
            IF NEW.session_id <> OLD.session_id OR NEW.event_id <> OLD.event_id
               OR NEW.facilitator_id <> OLD.facilitator_id THEN
                RAISE EXCEPTION 'an assignment keeps its session and facilitator' USING ERRCODE = '42501';
            END IF;
            IF NEW.status <> 'ACTIVE' THEN
                NEW.blocked := OLD.blocked;
                RETURN NEW;
            END IF;
        END IF;
        PERFORM set_config('app.is_system', 'on', true);
        SELECT e.phase, e.archived_at INTO ev
        FROM missions_programmeevent e WHERE e.id = NEW.event_id FOR SHARE;
        SELECT s.day_id INTO day FROM missions_retreatsession s WHERE s.id = NEW.session_id;
        SELECT d.state INTO day_state FROM missions_retreatday d WHERE d.id = day FOR SHARE;
        SELECT s.starts_at, s.ends_at INTO ses
        FROM missions_retreatsession s WHERE s.id = NEW.session_id FOR SHARE;
        PERFORM set_config('app.is_system', previous, true);
        IF ev.phase IS NULL OR ev.phase IN ('CANCELLED', 'COMPLETED') OR ev.archived_at IS NOT NULL
           OR day_state IS NULL OR day_state IN ('CANCELLED', 'COMPLETED') THEN
            RAISE EXCEPTION 'the event or day takes no facilitators' USING ERRCODE = '23514';
        END IF;
        IF ses.starts_at IS NULL OR ses.ends_at IS NULL THEN
            RAISE EXCEPTION 'a session needs its times before a facilitator' USING ERRCODE = '23514';
        END IF;
        PERFORM pg_advisory_xact_lock(hashtextextended('facilitator:' || NEW.facilitator_id::text, 0));
        NEW.blocked := tstzrange(ses.starts_at, ses.ends_at + missions_facilitator_buffer(), '[)');
        RETURN NEW;
    END;
    $$
    """,
    """
    CREATE OR REPLACE FUNCTION missions_move_blocked_periods() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
    DECLARE
        previous text := COALESCE(current_setting('app.is_system', true), '');
        assignment uuid;
    BEGIN
        PERFORM set_config('app.is_system', 'on', true);
        FOR assignment IN
            SELECT a.id FROM missions_facilitatorassignment a
            WHERE a.session_id = NEW.id AND a.status = 'ACTIVE' ORDER BY a.facilitator_id
        LOOP
            UPDATE missions_facilitatorassignment SET status = status WHERE id = assignment;
        END LOOP;
        PERFORM set_config('app.is_system', previous, true);
        RETURN NULL;
    END;
    $$
    """,
]
TRIGGERS = {
    "missions_day_scope_guard": (
        "missions_retreatday",
        "BEFORE INSERT OR UPDATE ON missions_retreatday FOR EACH ROW EXECUTE FUNCTION missions_guard_retreat_scope()",
    ),
    "missions_session_scope_guard": (
        "missions_retreatsession",
        "BEFORE INSERT OR UPDATE ON missions_retreatsession FOR EACH ROW "
        "EXECUTE FUNCTION missions_guard_retreat_scope()",
    ),
    "missions_assignment_blocked": (
        "missions_facilitatorassignment",
        "BEFORE INSERT OR UPDATE ON missions_facilitatorassignment FOR EACH ROW "
        "EXECUTE FUNCTION missions_set_blocked_period()",
    ),
    "missions_session_times_moved": (
        "missions_retreatsession",
        "AFTER UPDATE ON missions_retreatsession FOR EACH ROW "
        "WHEN (OLD.starts_at IS DISTINCT FROM NEW.starts_at OR OLD.ends_at IS DISTINCT FROM NEW.ends_at) "
        "EXECUTE FUNCTION missions_move_blocked_periods()",
    ),
}
FUNCTION_NAMES = (
    "missions_move_blocked_periods",
    "missions_set_blocked_period",
    "missions_guard_retreat_scope",
    "missions_facilitator_buffer",
)

FORWARD_SQL = [
    "CREATE EXTENSION IF NOT EXISTS btree_gist",
    *(f"ALTER TABLE {table} ADD CONSTRAINT {name} {key} ON DELETE RESTRICT" for name, (table, key) in KEYS.items()),
    *FUNCTIONS,
    *restrict_function_sql("missions_events_of_retreats(uuid[])", "missions_programmeevent"),
    "ALTER TABLE missions_facilitatorassignment ADD COLUMN blocked tstzrange",
    # A released assignment may outlive its session's times.
    "UPDATE missions_facilitatorassignment a SET blocked = CASE WHEN s.starts_at IS NULL THEN 'empty'::tstzrange "
    "ELSE tstzrange(s.starts_at, s.ends_at + missions_facilitator_buffer(), '[)') END "
    "FROM missions_retreatsession s WHERE s.id = a.session_id",
    "ALTER TABLE missions_facilitatorassignment ALTER COLUMN blocked SET NOT NULL",
    "ALTER TABLE missions_facilitatorassignment ADD CONSTRAINT missions_facilitator_free EXCLUDE USING gist "
    "(facilitator_id WITH =, blocked WITH &&) WHERE (status = 'ACTIVE')",
    *(f"CREATE TRIGGER {name} {clause}" for name, (_table, clause) in TRIGGERS.items()),
    *(statement for forward, _ in TABLES for statement in forward),
]
# The extension stays: other tables may use it.
REVERSE_SQL = [
    *(statement for _, reverse in TABLES for statement in reverse),
    *(f"DROP TRIGGER IF EXISTS {name} ON {table}" for name, (table, _clause) in TRIGGERS.items()),
    "ALTER TABLE missions_facilitatorassignment DROP CONSTRAINT IF EXISTS missions_facilitator_free",
    "ALTER TABLE missions_facilitatorassignment DROP COLUMN IF EXISTS blocked",
    *(f"DROP FUNCTION IF EXISTS {name}()" for name in FUNCTION_NAMES),
    "DROP FUNCTION IF EXISTS missions_events_of_retreats(uuid[])",
    *(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {name}" for name, (table, _key) in reversed(KEYS.items())),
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
        ("missions", "0001_initial"),
        ("teams", "0002_team_rules"),
        ("identity", "0008_scope_lookup_rights"),
    ]

    operations = [migrations.RunPython(forward, reverse)]

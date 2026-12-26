"""Who may see the programme, and what an event, its days, its volunteers and its approvals allow.

Row-level security decides who sees a row. Nobody writes with their own rights: the server's own code does, in
system context while still naming the person. The guards therefore apply in system context too.

A grant on an event opens that event alone. Its visits, retreat, days and sessions open only to a grant that
includes child activities, or to one of their own. A grant on a day opens the day and its sessions; one on a session
opens only the session. Neither opens the event they belong to: the server hands over its title and dates itself.
"""

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from apps.platform.db.append_only import append_only_sql
from apps.platform.db.guards import guard_sql, lookup_sql, refuse_if_sql
from apps.platform.db.row_policies import (
    IS_ACTOR,
    Policy,
    fixed_columns,
    holds_org_wide,
    owner_reads_sql,
    restrict_function_sql,
    role_array,
    secure_table,
)

EVENT = "missions_programmeevent"
TRIP = "missions_missiontripprofile"
VISIT = "missions_schoolvisitprofile"
DAY = "missions_retreatday"
SESSION = "missions_retreatsession"
PARTICIPATION = "missions_eventparticipation"
ASSIGNMENT = "missions_volunteerassignment"
DAY_ATTENDANCE = "missions_retreatdayattendance"
COHORT = "missions_schoolcohortdaycount"
LOGISTICS = "missions_logisticsitem"
APPROVAL = "missions_planapproval"
SCHEDULE = "missions_schedulechange"
REMINDER = "missions_programmereminderintent"
PACK = "missions_operationspackticket"

# Fixed copies of the policy's role set and the domain's moves, so this migration never changes meaning; tests
# compare them.
VIEWERS = (
    "System Admin",
    "Leadership coordinator",
    "Event coordinator",
    "Mission coordinator",
    "Retreat coordinator",
    "US board liaison",
    "Selected graduate facilitator",
    "Mission team member",
    "Safeguarding focal point",
)
PHASE_MOVES = (
    ("CANCELLED", "DRAFT"),
    ("CONFIRMED", "CANCELLED"),
    ("CONFIRMED", "IN_PROGRESS"),
    ("CONFIRMED", "PLANNED"),
    ("DRAFT", "CANCELLED"),
    ("DRAFT", "PLANNED"),
    ("IN_PROGRESS", "CANCELLED"),
    ("IN_PROGRESS", "COMPLETED"),
    ("PLANNED", "CANCELLED"),
    ("PLANNED", "CONFIRMED"),
)
LEGAL_MOVES = ", ".join(f"('{source}', '{target}')" for source, target in PHASE_MOVES)
ROLES = role_array(VIEWERS)

HELPERS = {
    "missions_visible_event_ids": (
        EVENT,
        """
        SELECT ARRAY(
            SELECT unnest(app_granted_scope_ids('EVENT', ROLES))
            UNION
            SELECT e.id FROM missions_programmeevent e
            WHERE e.parent_event_id IN (
                SELECT g.scope_id FROM app_live_grants(ROLES) g
                WHERE g.scope_type = 'EVENT' AND g.include_descendants)
        )
        """.replace("ROLES", ROLES),
    ),
    "missions_visible_day_ids": (
        DAY,
        """
        SELECT ARRAY(
            SELECT unnest(app_granted_scope_ids('RETREAT_DAY', ROLES))
            UNION
            SELECT d.id FROM missions_retreatday d JOIN missions_programmeevent r ON r.id = d.retreat_id
            WHERE r.parent_event_id IN (
                SELECT g.scope_id FROM app_live_grants(ROLES) g
                WHERE g.scope_type = 'EVENT' AND g.include_descendants)
        )
        """.replace("ROLES", ROLES),
    ),
    "missions_visible_session_ids": (
        SESSION,
        """
        SELECT ARRAY(
            SELECT unnest(app_granted_scope_ids('RETREAT_SESSION', ROLES))
            UNION
            SELECT s.id FROM missions_retreatsession s WHERE s.day_id = ANY (missions_visible_day_ids())
        )
        """.replace("ROLES", ROLES),
    ),
}

# The lookups run with the owner's rights, and row-level security binds the owner too.
OWNER_READS = [owner_reads_sql(table) for table in (EVENT, DAY, SESSION)]

# Each of these is looked up once for the statement, not once for each row.
ORG_WIDE = holds_org_wide(VIEWERS)
EVENTS = "ANY ((SELECT missions_visible_event_ids())::uuid[])"
DAYS = "ANY ((SELECT missions_visible_day_ids())::uuid[])"
SESSIONS = "ANY ((SELECT missions_visible_session_ids())::uuid[])"
# A line about a visit, a day or a session is part of that activity, so the mission alone does not open it.
SUBJECT = f"event_id = {EVENTS} AND (subject_id = {EVENTS} OR subject_id = {DAYS} OR subject_id = {SESSIONS})"

READ = {
    EVENT: f"{ORG_WIDE} OR id = {EVENTS}",
    TRIP: f"{ORG_WIDE} OR event_id = {EVENTS}",
    VISIT: f"{ORG_WIDE} OR event_id = {EVENTS}",
    DAY: f"{ORG_WIDE} OR id = {DAYS}",
    SESSION: f"{ORG_WIDE} OR id = {SESSIONS}",
    PARTICIPATION: f"{ORG_WIDE} OR event_id = {EVENTS}",
    ASSIGNMENT: f"{ORG_WIDE} OR (day_id IS NULL AND event_id = {EVENTS}) OR day_id = {DAYS} OR session_id = {SESSIONS}",
    DAY_ATTENDANCE: f"{ORG_WIDE} OR day_id = {DAYS}",
    COHORT: f"{ORG_WIDE} OR day_id = {DAYS}",
    LOGISTICS: f"{ORG_WIDE} OR event_id = {EVENTS}",
    APPROVAL: f"{ORG_WIDE} OR event_id = {EVENTS}",
    SCHEDULE: f"{ORG_WIDE} OR ({SUBJECT})",
    REMINDER: f"{ORG_WIDE} OR ({SUBJECT})",
    PACK: f"requested_by_id = {IS_ACTOR} AND ({ORG_WIDE} OR event_id = {EVENTS})",
}
SECURED = [secure_table(table, [Policy("read", "SELECT", condition)]) for table, condition in READ.items()]
# They refuse a change out loud, so even a change that finds its rows is turned down.
APPEND_ONLY = [append_only_sql(table) for table in (APPROVAL, SCHEDULE)]
FIXED = [
    fixed_columns(table, columns, name="fixed", even_for_the_system=True)
    for table, columns in {
        EVENT: ("id", "scope_kind", "parent_event_id", "type", "created_at", "created_by_id"),
        DAY: ("id", "scope_kind", "retreat_id", "day_number"),
        SESSION: ("id", "scope_kind", "day_id"),
        PARTICIPATION: ("event_id", "member_id"),
        ASSIGNMENT: ("event_id", "day_id", "session_id", "member_id", "role", "exclusive"),
        DAY_ATTENDANCE: ("day_id", "participation_id"),
        COHORT: ("day_id", "school_id"),
        LOGISTICS: ("event_id",),
        REMINDER: ("event_id", "kind", "subject_id", "programme_revision", "due_at"),
        PACK: ("event_id", "requested_by_id", "programme_revision", "created_at", "expires_at"),
    }.items()
]

# Reschedules move many bookings of one person together, so the overlap is judged when they have all moved.
FREE = "missions_volunteer_free"
KEYS = {
    "missions_event_scope_registered": (EVENT, "(id, scope_kind) REFERENCES identity_scopenode (id, kind)"),
    "missions_day_scope_registered": (DAY, "(id, scope_kind) REFERENCES identity_scopenode (id, kind)"),
    "missions_session_scope_registered": (SESSION, "(id, scope_kind) REFERENCES identity_scopenode (id, kind)"),
}

GUARD_EVENT = """
    IF TG_OP = 'INSERT' THEN
        PERFORM missions_refuse_if(
            NEW.phase <> 'DRAFT' OR NEW.version <> 1 OR NEW.programme_revision <> 1 OR NEW.archived_at IS NOT NULL,
            'an event starts as a draft');
        IF NEW.parent_event_id IS NOT NULL THEN
            SELECT p.type, p.parent_event_id, p.archived_at INTO parent
            FROM missions_programmeevent p WHERE p.id = NEW.parent_event_id FOR SHARE;
            PERFORM missions_refuse_if(
                parent.type IS DISTINCT FROM 'MISSION_TRIP' OR parent.parent_event_id IS NOT NULL
                OR parent.archived_at IS NOT NULL,
                'only a current mission trip has child activities');
        END IF;
    ELSE
        PERFORM missions_refuse_if(NEW.version <= OLD.version, 'every change to an event counts its version up');
        PERFORM missions_refuse_if(
            NEW.programme_revision < OLD.programme_revision, 'the programme revision never goes back');
        IF NEW.phase <> OLD.phase THEN
            PERFORM missions_refuse_if(
                (OLD.phase, NEW.phase) NOT IN (LEGAL_MOVES), 'an event cannot take that step');
            IF NEW.type = 'MISSION_TRIP' AND NEW.phase IN ('CONFIRMED', 'IN_PROGRESS') THEN
                SELECT count(*) INTO approved FROM (
                    SELECT DISTINCT ON (a.category) a.outcome FROM missions_planapproval a
                    WHERE a.event_id = NEW.id AND a.programme_revision = NEW.programme_revision
                    ORDER BY a.category, a.decided_at DESC, a.id DESC
                ) latest WHERE latest.outcome = 'APPROVED';
                PERFORM missions_refuse_if(approved <> 3, 'a mission trip runs on an approved plan');
            END IF;
        END IF;
    END IF;
""".replace("LEGAL_MOVES", LEGAL_MOVES)

GUARD_PROFILE = """
    PERFORM missions_refuse_if(
        NOT EXISTS (SELECT 1 FROM missions_programmeevent e WHERE e.id = NEW.event_id AND e.type = TG_ARGV[0]),
        'these details belong to another type of event');
"""

GUARD_DAY = """
    PERFORM missions_refuse_if(
        NOT EXISTS (
            SELECT 1 FROM missions_programmeevent e JOIN identity_scopenode n ON n.id = NEW.id AND n.parent_id = e.id
            WHERE e.id = NEW.retreat_id AND e.type = 'RETREAT'),
        'a retreat day belongs to a retreat and is registered under it');
"""

GUARD_SESSION = """
    PERFORM missions_refuse_if(
        NOT EXISTS (
            SELECT 1 FROM missions_retreatday d JOIN identity_scopenode n ON n.id = NEW.id AND n.parent_id = d.retreat_id
            WHERE d.id = NEW.day_id),
        'a session is registered under the retreat of its day');
"""

GUARD_PARTICIPATION = """
    IF NEW."group" = 'GRAD_LEADER' AND (TG_OP = 'INSERT' OR NEW."group" <> OLD."group") THEN
        PERFORM missions_refuse_if(
            NOT EXISTS (
                SELECT 1 FROM teams_teammember m WHERE m.id = NEW.member_id AND m.graduate_id IS NOT NULL FOR SHARE),
            'a graduate leader is linked to their graduate record');
    END IF;
"""

# The arguments are the columns that name a member. A new foreign key is only checked at commit, too late to stop the
# member from being given another account meanwhile.
HOLD_MEMBERS = """
    SELECT array_agg((to_jsonb(NEW) ->> name)::uuid) INTO named FROM unnest(TG_ARGV) name
    WHERE TG_OP = 'INSERT' OR to_jsonb(NEW) -> name IS DISTINCT FROM to_jsonb(OLD) -> name;
    PERFORM 1 FROM teams_teammember m WHERE m.id = ANY (named) ORDER BY m.id FOR SHARE;
"""

GUARD_DAY_ATTENDANCE = """
    PERFORM missions_refuse_if(
        NOT EXISTS (
            SELECT 1 FROM missions_retreatday d JOIN missions_eventparticipation p ON p.event_id = d.retreat_id
            WHERE d.id = NEW.day_id AND p.id = NEW.participation_id),
        'attendance on a day is for the people of its retreat');
"""

# Two overlapping bookings made at the same moment would otherwise wait for each other inside the constraint.
GUARD_ASSIGNMENT = """
    PERFORM missions_refuse_if(
        NOT EXISTS (
            SELECT 1 FROM missions_programmeevent e
            LEFT JOIN missions_retreatday d ON d.id = NEW.day_id
            LEFT JOIN missions_retreatsession s ON s.id = NEW.session_id
            WHERE e.id = NEW.event_id
              AND (NEW.day_id IS NULL OR d.retreat_id = e.id)
              AND (NEW.session_id IS NULL OR s.day_id = d.id)),
        'an assignment names a day and session of its own event');
    IF NEW.status = 'CONFIRMED' THEN
        PERFORM pg_advisory_xact_lock(hashtextextended('missions.schedule:' || NEW.member_id::text, 0));
    END IF;
    NEW.busy := tstzrange(
        NEW.starts_at - make_interval(mins => NEW.buffer_before),
        NEW.ends_at + make_interval(mins => NEW.buffer_after), '[)');
"""

GUARD_APPROVAL = """
    SELECT e.type, e.programme_revision, e.archived_at INTO plan FROM missions_programmeevent e WHERE e.id = NEW.event_id FOR SHARE;
    PERFORM missions_refuse_if(plan.type IS DISTINCT FROM 'MISSION_TRIP', 'only the plan of a mission trip is approved');
    PERFORM missions_refuse_if(
        NEW.programme_revision <> plan.programme_revision, 'a decision is about the plan as it stands');
    PERFORM missions_refuse_if(
        NEW.decided_by_id IS DISTINCT FROM app_actor_id(), 'a record names the person who made it');
    IF NEW.outcome = 'WITHDRAWN' THEN
        SELECT a.outcome INTO latest FROM missions_planapproval a
        WHERE a.event_id = NEW.event_id AND a.category = NEW.category
          AND a.programme_revision = NEW.programme_revision
        ORDER BY a.decided_at DESC, a.id DESC LIMIT 1;
        PERFORM missions_refuse_if(latest IS DISTINCT FROM 'APPROVED', 'only an approval is withdrawn');
    END IF;
"""

GUARD_SCHEDULE = """
    PERFORM missions_refuse_if(
        NOT EXISTS (
            SELECT 1 FROM missions_programmeevent e
            WHERE e.id = NEW.event_id AND e.parent_event_id IS NULL AND e.programme_revision = NEW.programme_revision),
        'a change of schedule belongs to the plan as it stands');
    PERFORM missions_refuse_if(
        NEW.changed_by_id IS DISTINCT FROM app_actor_id(), 'a record names the person who made it');
"""

GUARD_REMINDER = """
    PERFORM missions_refuse_if(
        NEW.status <> OLD.status AND (OLD.status, NEW.status) NOT IN (
            ('PENDING', 'QUEUED'), ('PENDING', 'SUPPRESSED'), ('QUEUED', 'SUPPRESSED')),
        'a suppressed reminder is final');
"""

GUARD_PACK = """
    PERFORM missions_refuse_if(
        OLD.revoked_at IS NOT NULL AND (
            NEW.revoked_at IS NULL OR NEW.snapshot_json <> '{}'::jsonb OR NEW.download_count <> OLD.download_count),
        'a withdrawn pack stays withdrawn');
    PERFORM missions_refuse_if(
        NEW.revoked_at IS NULL AND NEW.snapshot_json <> OLD.snapshot_json, 'a pack keeps what it was made with');
"""

CHECK_RETREAT = """
    checked := CASE WHEN TG_TABLE_NAME = 'missions_retreatday' THEN (to_jsonb(NEW) ->> 'retreat_id')::uuid ELSE NEW.id END;
    SELECT count(*) AS total, count(d.local_date) AS dated,
           count(DISTINCT d.local_date - d.day_number::int) AS starts INTO days
    FROM missions_retreatday d WHERE d.retreat_id = checked;
    PERFORM missions_refuse_if(days.total <> 3, 'a retreat has exactly three days');
    PERFORM missions_refuse_if(
        days.dated NOT IN (0, 3) OR (days.dated = 3 AND days.starts <> 1), 'the days of a retreat follow each other');
"""

# (table, trigger and function, events, variables, body)
GUARDS = [
    (EVENT, "missions_guard_event", "INSERT OR UPDATE", "parent record; approved integer;", GUARD_EVENT),
    (DAY, "missions_guard_day", "INSERT", "", GUARD_DAY),
    (SESSION, "missions_guard_session", "INSERT", "", GUARD_SESSION),
    (PARTICIPATION, "missions_guard_participation", "INSERT OR UPDATE", "", GUARD_PARTICIPATION),
    (DAY_ATTENDANCE, "missions_guard_day_attendance", "INSERT", "", GUARD_DAY_ATTENDANCE),
    (ASSIGNMENT, "missions_guard_assignment", "INSERT OR UPDATE", "", GUARD_ASSIGNMENT),
    (APPROVAL, "missions_guard_approval", "INSERT", "plan record; latest text;", GUARD_APPROVAL),
    (SCHEDULE, "missions_guard_schedule", "INSERT", "", GUARD_SCHEDULE),
    (REMINDER, "missions_guard_reminder", "UPDATE", "", GUARD_REMINDER),
    (PACK, "missions_guard_pack", "UPDATE", "", GUARD_PACK),
]
NAMES_MEMBERS = {
    EVENT: ("owner_id",),
    TRIP: ("us_liaison_id", "kenya_coordinator_id"),
    VISIT: ("contact_member_id",),
    SESSION: ("owner_id",),
    PARTICIPATION: ("member_id",),
    ASSIGNMENT: ("member_id",),
    COHORT: ("custodian_id",),
    LOGISTICS: ("responsible_id",),
}
PROFILES = {TRIP: "MISSION_TRIP", VISIT: "SCHOOL_VISIT"}
# The programme's own records stay, whoever asks.
KEPT = (EVENT, TRIP, VISIT, DAY, SESSION)
COMPLETE = {EVENT: "WHEN (NEW.type = 'RETREAT')", DAY: ""}

FORWARD_SQL = [
    "CREATE EXTENSION IF NOT EXISTS btree_gist",
    refuse_if_sql("missions_refuse_if"),
    *(statement for forward, _ in OWNER_READS for statement in forward),
    *(lookup_sql(name, "uuid[]", query) for name, (_, query) in HELPERS.items()),
    *(statement for name, (table, _) in HELPERS.items() for statement in restrict_function_sql(f"{name}()", table)),
    *(
        f"ALTER TABLE {table} ADD CONSTRAINT {name} FOREIGN KEY {key} ON DELETE RESTRICT"
        for name, (table, key) in KEYS.items()
    ),
    f"ALTER TABLE {ASSIGNMENT} ADD COLUMN busy tstzrange NOT NULL",
    f"ALTER TABLE {ASSIGNMENT} ADD CONSTRAINT {FREE} EXCLUDE USING gist (member_id WITH =, busy WITH &&) "
    "WHERE (status = 'CONFIRMED' AND exclusive) DEFERRABLE INITIALLY IMMEDIATE",
    *(statement for _, name, _, variables, body in GUARDS for statement in guard_sql(name, variables, body)),
    *(
        f"CREATE TRIGGER {name} BEFORE {events} ON {table} FOR EACH ROW EXECUTE FUNCTION {name}()"
        for table, name, events, _, _ in GUARDS
    ),
    *guard_sql("missions_guard_profile", "", GUARD_PROFILE),
    *(
        f"CREATE TRIGGER missions_guard_profile BEFORE INSERT ON {table} FOR EACH ROW "
        f"EXECUTE FUNCTION missions_guard_profile('{kind}')"
        for table, kind in PROFILES.items()
    ),
    *guard_sql("missions_hold_members", "named uuid[];", HOLD_MEMBERS),
    *(
        f"CREATE TRIGGER missions_hold_members BEFORE INSERT OR UPDATE ON {table} FOR EACH ROW "
        f"EXECUTE FUNCTION missions_hold_members({', '.join(repr(column) for column in columns)})"
        for table, columns in NAMES_MEMBERS.items()
    ),
    *guard_sql("missions_check_retreat", "checked uuid; days record;", CHECK_RETREAT),
    *(
        f"CREATE CONSTRAINT TRIGGER missions_check_retreat AFTER INSERT OR UPDATE ON {table} "
        f"DEFERRABLE INITIALLY DEFERRED FOR EACH ROW {condition} EXECUTE FUNCTION missions_check_retreat()"
        for table, condition in COMPLETE.items()
    ),
    *(
        f"CREATE TRIGGER {table}_no_delete BEFORE DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION app_refuse_change()"
        for table in KEPT
    ),
    *(statement for forward, _ in (*FIXED, *APPEND_ONLY, *SECURED) for statement in forward),
]
# The extension stays: other tables may use it.
REVERSE_SQL = [
    *(statement for _, reverse in (*SECURED, *APPEND_ONLY, *FIXED) for statement in reverse),
    *(f"DROP TRIGGER IF EXISTS {table}_no_delete ON {table}" for table in KEPT),
    *(f"DROP TRIGGER IF EXISTS missions_check_retreat ON {table}" for table in COMPLETE),
    *(f"DROP TRIGGER IF EXISTS missions_hold_members ON {table}" for table in NAMES_MEMBERS),
    *(f"DROP TRIGGER IF EXISTS missions_guard_profile ON {table}" for table in PROFILES),
    *(f"DROP TRIGGER IF EXISTS {name} ON {table}" for table, name, _, _, _ in GUARDS),
    f"ALTER TABLE {ASSIGNMENT} DROP CONSTRAINT IF EXISTS {FREE}",
    f"ALTER TABLE {ASSIGNMENT} DROP COLUMN IF EXISTS busy",
    *(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {name}" for name, (table, _) in KEYS.items()),
    *(f"DROP FUNCTION IF EXISTS {name}()" for _, name, _, _, _ in GUARDS),
    "DROP FUNCTION IF EXISTS missions_guard_profile()",
    "DROP FUNCTION IF EXISTS missions_hold_members()",
    "DROP FUNCTION IF EXISTS missions_check_retreat()",
    *(f"DROP FUNCTION IF EXISTS {name}()" for name in reversed(HELPERS)),
    *(statement for _, reverse in OWNER_READS for statement in reverse),
    "DROP FUNCTION IF EXISTS missions_refuse_if(boolean, text)",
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
        ("missions", "0001_initial"),
        ("identity", "0011_scope_lookup_rights"),
        ("platform", "0008_restore_control_copies"),
        ("teams", "0003_members_keep_their_account"),
    ]

    operations = [migrations.RunPython(forward, reverse)]

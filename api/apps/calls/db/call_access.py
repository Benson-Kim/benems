"""Who may read calls, and what their rows must satisfy whichever code writes them.

A call opens to the people of its conversation. Who else is in it shows only to those who were let in, and people who
wait show only to those who can let them in. Whether someone was let in is asked of one function that reads past the
caller's own rules, so the table of participants never asks itself. Only the server writes, after its own checks.

A database that has been migrated already ran these statements, so changing them takes a migration of its own.
"""

from __future__ import annotations

from apps.calls.domain.call_rules import RECORDING_OFFICERS, SUPERVISORS_NEEDED
from apps.platform.db.append_only import append_only_sql
from apps.platform.db.guards import guard_sql, refuse_if_sql
from apps.platform.db.row_policies import (
    IS_ACTOR,
    Policy,
    fixed_columns,
    owner_reads_sql,
    restrict_function_sql,
    secure_table,
    through,
)

SESSION = "calls_callsession"
PARTICIPANT = "calls_callparticipant"
TOKEN = "calls_jointokenissue"  # noqa: S105 (a table name)
ACTIVATION = "calls_recordingactivation"
CONSENT = "calls_recordingconsent"
RECEIPT = "calls_webhookreceipt"

ADMITTED_CHECK = "app_is_admitted_call_participant(uuid, text)"
_READER = "SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp"
_ACTIVE = "('ringing', 'live', 'safeguarding_paused')"
_INSIDE = "('admitted', 'connected')"
_WAITING = "('waiting_room', 'waiting_for_supervisors')"

# The conversation's own check counts only the chosen access while it is live, and an account that may still act.
IS_ADMITTED = f"""
    CREATE FUNCTION app_is_admitted_call_participant(target_call_id uuid, target_row_state text DEFAULT NULL)
    RETURNS boolean
    LANGUAGE sql STABLE {_READER} AS $$
        SELECT EXISTS (
            SELECT 1 FROM public.calls_callparticipant me
            JOIN public.calls_callsession c ON c.id = me.call_id
            WHERE me.call_id = target_call_id AND me.user_id = public.app_actor_id() AND me.state IN {_INSIDE}
              AND (target_row_state IS NULL OR target_row_state NOT IN {_WAITING}
                   OR me.call_role IN ('host', 'co_host', 'supervisor'))
              AND public.app_is_active_chat_member(c.chat_room_id))
    $$
"""  # noqa: S608 (fixed names)

READ = {
    SESSION: "app_is_active_chat_member(chat_room_id)",
    PARTICIPANT: f"(user_id = {IS_ACTOR} AND {through(SESSION, 'call_id', 'true')}) "
    "OR app_is_admitted_call_participant(call_id, state)",
    ACTIVATION: "app_is_admitted_call_participant(call_id)",
    CONSENT: "app_is_admitted_call_participant(call_id)",
}
CLOSED = (TOKEN, RECEIPT)
SECURED = [
    *(secure_table(table, [Policy("read", "SELECT", condition)]) for table, condition in READ.items()),
    *(secure_table(table, []) for table in CLOSED),
]
OWNER_READS = [owner_reads_sql(table) for table in (SESSION, PARTICIPANT)]
FIXED = [
    fixed_columns(table, columns, name="fixed", even_for_the_system=True)
    for table, columns in {
        SESSION: (
            "chat_room_id",
            "scope_type",
            "scope_id",
            "meeting_kind",
            "livekit_room_name",
            "encryption_mode",
            "created_by_id",
            "created_at",
        ),
        PARTICIPANT: ("call_id", "user_id", "joined_at"),
    }.items()
]
KEPT = (SESSION, PARTICIPANT)
APPEND_ONLY = [append_only_sql(table) for table in (TOKEN, ACTIVATION, CONSENT, RECEIPT)]

# (table, columns, what they point at)
KEYS = {
    "calls_session_room_exists": (SESSION, "chat_room_id", "messaging_chatroom (id)"),
    "calls_participant_owns_device": (PARTICIPANT, "device_id, user_id", "messaging_chatdevice (id, user_id)"),
    "calls_token_participant_in_call": (TOKEN, "participant_id, call_id", f"{PARTICIPANT} (id, call_id)"),
}

# Someone watches over a call while they are connected to it, are in the conversation for that, and are still cleared.
SUPERVISORS = f"""
    CREATE FUNCTION calls_connected_supervisors(target_call_id uuid) RETURNS bigint
    LANGUAGE sql STABLE SET search_path = pg_catalog, public, pg_temp AS $$
        SELECT count(DISTINCT cp.user_id) FROM {PARTICIPANT} cp
        JOIN {SESSION} c ON c.id = cp.call_id
        JOIN messaging_chatroomparticipant p ON p.room_id = c.chat_room_id AND p.user_id = cp.user_id
            AND p.left_at IS NULL AND p.capacity = 'supervisor'
        JOIN identity_appuser u ON u.id = cp.user_id
        WHERE cp.call_id = target_call_id AND cp.state = 'connected'
          AND u.is_active AND u.deactivated_at IS NULL AND NOT u.recovery_pending
          AND EXISTS (
              SELECT 1 FROM identity_safeguardingappointmentapproval a
              WHERE a.target_user_id = cp.user_id AND a.status = 'consumed')
          AND EXISTS (
              SELECT 1 FROM identity_rolegrant g WHERE g.user_id = cp.user_id AND g.revoked_at IS NULL
                AND g.valid_from <= statement_timestamp()
                AND (g.valid_until IS NULL OR g.valid_until > statement_timestamp())
                AND (g.has_safeguarding_grant OR g.role = 'Safeguarding focal point'))
    $$
"""  # noqa: S608 (fixed names)

GUARD_SESSION = f"""
    IF TG_OP = 'INSERT' THEN
        SELECT r.room_kind, r.scope_type, r.scope_id INTO place FROM messaging_chatroom r WHERE r.id = NEW.chat_room_id;
        PERFORM calls_refuse_if(
            NEW.scope_type <> place.scope_type OR NEW.scope_id IS DISTINCT FROM place.scope_id,
            'a call belongs where its conversation does');
        PERFORM calls_refuse_if(
            (NEW.meeting_kind = 'safeguarded_minor') <> (place.room_kind = 'safeguarded_beneficiary'),
            'a call in a conversation that is watched over is watched over');
        PERFORM calls_refuse_if(
            NEW.meeting_kind = 'board_governance' AND NOT EXISTS (
                SELECT 1 FROM workspaces_committeeworkspace w
                WHERE place.room_kind = 'committee' AND w.id = NEW.scope_id AND w.governance_kind = 'board'),
            'only a board holds a board meeting');
        PERFORM calls_refuse_if(NEW.state NOT IN ('scheduled', 'ringing'), 'a call starts by ringing');
        PERFORM calls_refuse_if(NEW.recording_status <> 'off', 'a call does not start with its recording');
    ELSE
        PERFORM calls_refuse_if(OLD.state = 'ended' AND NEW.state <> 'ended', 'a call that ended stays ended');
        PERFORM calls_refuse_if(OLD.state <> 'scheduled' AND NEW.state = 'scheduled', 'a call that started did start');
        PERFORM calls_refuse_if(
            NEW.safeguarding_pause_count NOT IN (OLD.safeguarding_pause_count, OLD.safeguarding_pause_count + 1)
            OR NEW.safeguarding_pause_total_seconds < OLD.safeguarding_pause_total_seconds
            OR (NEW.state = 'safeguarding_paused' AND OLD.state <> 'safeguarding_paused'
                AND NEW.safeguarding_pause_count = OLD.safeguarding_pause_count),
            'every pause of a call counts');
        PERFORM calls_refuse_if(
            NEW.required_min_mls_epoch < OLD.required_min_mls_epoch OR NEW.version < OLD.version,
            'a call counts up');
        PERFORM calls_refuse_if(
            NEW.state = 'live' AND OLD.state <> 'live' AND NEW.meeting_kind = 'safeguarded_minor'
            AND calls_connected_supervisors(NEW.id) < {SUPERVISORS_NEEDED},
            'two vetted adults watch over a call with a minor');
        IF NEW.recording_status = 'starting' AND OLD.recording_status <> 'starting' THEN
            PERFORM calls_refuse_if(
                (SELECT count(*) FROM {ACTIVATION} a WHERE a.call_id = NEW.id) < {RECORDING_OFFICERS},
                'two officers agree to a recording');
            PERFORM calls_refuse_if(
                NOT EXISTS (SELECT 1 FROM {PARTICIPANT} p WHERE p.call_id = NEW.id AND p.state = 'connected')
                OR EXISTS (
                    SELECT 1 FROM {PARTICIPANT} p
                    LEFT JOIN LATERAL (
                        SELECT k.consent_action FROM {CONSENT} k WHERE k.call_id = p.call_id AND k.user_id = p.user_id
                        ORDER BY k.created_at DESC, k.id DESC LIMIT 1) latest ON true
                    WHERE p.call_id = NEW.id AND p.state = 'connected'
                      AND latest.consent_action IS DISTINCT FROM 'GRANTED'),
                'everyone in a recorded meeting agreed to it');
            PERFORM calls_refuse_if(
                EXISTS (
                    SELECT 1 FROM {PARTICIPANT} p JOIN beneficiaries_beneficiary b ON b.user_id = p.user_id
                    WHERE p.call_id = NEW.id),
                'nobody we support is recorded');
        END IF;
    END IF;
"""  # noqa: S608 (fixed names)
GUARD_PARTICIPANT = f"""
    SELECT c.state, c.meeting_kind, c.chat_room_id INTO place FROM {SESSION} c WHERE c.id = NEW.call_id;
    SELECT p.capacity INTO own_capacity FROM messaging_chatroomparticipant p
    WHERE p.room_id = place.chat_room_id AND p.user_id = NEW.user_id AND p.left_at IS NULL;
    IF TG_OP = 'UPDATE' THEN
        PERFORM calls_refuse_if(
            OLD.state IN ('kicked', 'evicted') AND NEW.state <> OLD.state, 'someone taken out of a call stays out');
        PERFORM calls_refuse_if(
            NEW.rejoin_seq NOT IN (OLD.rejoin_seq, OLD.rejoin_seq + 1), 'connections are counted one at a time');
        was_inside := OLD.state IN {_INSIDE};
    ELSE
        was_inside := false;
    END IF;
    IF NEW.state IN {_INSIDE} OR NEW.state IN {_WAITING} THEN
        PERFORM calls_refuse_if(place.state NOT IN {_ACTIVE}, 'people are only in a call that is open');
    END IF;
    IF NEW.state IN {_INSIDE} AND NOT was_inside THEN
        PERFORM calls_refuse_if(own_capacity IS NULL, 'a call is for the people of its conversation');
        PERFORM calls_refuse_if(
            place.meeting_kind <> 'safeguarded_minor' AND messaging_is_minor_account(NEW.user_id),
            'someone under eighteen does not take part here');
        PERFORM calls_refuse_if(
            place.meeting_kind = 'safeguarded_minor' AND own_capacity <> 'supervisor'
            AND calls_connected_supervisors(NEW.call_id) < {SUPERVISORS_NEEDED},
            'two vetted adults come in first');
    END IF;
"""  # noqa: S608 (fixed names)
GUARD_TOKEN = f"""
    SELECT p.state, p.rejoin_seq, c.state AS call_state, c.required_min_mls_epoch, r.current_epoch INTO place
    FROM {PARTICIPANT} p JOIN {SESSION} c ON c.id = p.call_id JOIN messaging_chatroom r ON r.id = c.chat_room_id
    WHERE p.id = NEW.participant_id;
    PERFORM calls_refuse_if(
        place.state NOT IN {_INSIDE} OR place.call_state NOT IN {_ACTIVE}, 'a token is for someone who was let in');
    PERFORM calls_refuse_if(
        NEW.rejoin_seq <> place.rejoin_seq OR NEW.mls_epoch <> place.current_epoch
        OR NEW.mls_epoch < place.required_min_mls_epoch,
        'a token names the present keys');
    PERFORM calls_refuse_if(
        NEW.nbf NOT BETWEEN clock_timestamp() - interval '5 minutes' AND clock_timestamp() + interval '5 minutes',
        'a token is recorded when it is given out');
"""  # noqa: S608 (fixed names)
GUARD_ACTIVATION = f"""
    PERFORM calls_refuse_if(
        NOT EXISTS (
            SELECT 1 FROM {SESSION} c
            JOIN workspaces_committeemembership m ON m.workspace_id = c.scope_id AND m.user_id = NEW.officer_id
            WHERE c.id = NEW.call_id AND c.state IN {_ACTIVE} AND c.encryption_mode = 'board_governance_recorded'
              AND m.ended_at IS NULL AND m.office IN ('chair', 'secretary', 'treasurer')),
        'an officer of the board agrees to its recording');
"""  # noqa: S608 (fixed names)
GUARD_CONSENT = f"""
    PERFORM calls_refuse_if(
        NOT EXISTS (
            SELECT 1 FROM {SESSION} c JOIN {PARTICIPANT} p ON p.call_id = c.id
            WHERE c.id = NEW.call_id AND p.user_id = NEW.user_id AND c.encryption_mode = 'board_governance_recorded'),
        'people answer for the meeting they are in');
"""  # noqa: S608 (fixed names)
# (table, trigger and function, events, variables, body)
GUARDS = [
    (SESSION, "calls_guard_session", "INSERT OR UPDATE", "place record;", GUARD_SESSION),
    (
        PARTICIPANT,
        "calls_guard_participant",
        "INSERT OR UPDATE",
        "place record; own_capacity text; was_inside boolean;",
        GUARD_PARTICIPANT,
    ),
    (TOKEN, "calls_guard_token", "INSERT", "place record;", GUARD_TOKEN),
    (ACTIVATION, "calls_guard_activation", "INSERT", "", GUARD_ACTIVATION),
    (CONSENT, "calls_guard_consent", "INSERT", "", GUARD_CONSENT),
]

FORWARD_SQL = [
    refuse_if_sql("calls_refuse_if"),
    *(
        f"ALTER TABLE {table} ADD CONSTRAINT {name} FOREIGN KEY ({columns}) REFERENCES {target} ON DELETE RESTRICT"
        for name, (table, columns, target) in KEYS.items()
    ),
    *(statement for forward, _ in OWNER_READS for statement in forward),
    IS_ADMITTED,
    *restrict_function_sql(ADMITTED_CHECK, SESSION),
    SUPERVISORS,
    *(statement for _, name, _, variables, body in GUARDS for statement in guard_sql(name, variables, body)),
    *(
        f"CREATE TRIGGER {name} BEFORE {events} ON {table} FOR EACH ROW EXECUTE FUNCTION {name}()"
        for table, name, events, _, _ in GUARDS
    ),
    *(
        f"CREATE TRIGGER {table}_no_delete BEFORE DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION app_refuse_change()"
        for table in KEPT
    ),
    *(statement for forward, _ in (*FIXED, *APPEND_ONLY, *SECURED) for statement in forward),
]
REVERSE_SQL = [
    *(statement for _, reverse in reversed((*FIXED, *APPEND_ONLY, *SECURED)) for statement in reverse),
    *(f"DROP TRIGGER IF EXISTS {table}_no_delete ON {table}" for table in KEPT),
    *(f"DROP TRIGGER IF EXISTS {name} ON {table}" for table, name, _, _, _ in GUARDS),
    *(f"DROP FUNCTION IF EXISTS {name}()" for _, name, _, _, _ in GUARDS),
    "DROP FUNCTION IF EXISTS calls_connected_supervisors(uuid)",
    f"DROP FUNCTION IF EXISTS {ADMITTED_CHECK}",
    *(statement for _, reverse in OWNER_READS for statement in reverse),
    *(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {name}" for name, (table, _, _) in KEYS.items()),
    "DROP FUNCTION IF EXISTS calls_refuse_if(boolean, text)",
]

"""Who may read encrypted chat, and what its rows must satisfy whichever code writes them.

A room opens to the people in it, each only while they act under the access that brought them in. Whether someone is in
a room is asked of one function that reads past the caller's own rules, so the table of participants never asks itself.
Every change is made by the server after its own checks; nobody else may write.

A database that has been migrated already ran these statements, so changing them takes a migration of its own.
"""

from __future__ import annotations

from apps.messaging.db.envelope_table import ADD_MONTHS, CREATE_ADD_MONTHS, MONTHS_AHEAD
from apps.messaging.db.envelope_table import TABLE as ENVELOPE
from apps.platform.db.append_only import append_only_sql, purgeable_append_only_sql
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

DEVICE = "messaging_chatdevice"
KEY_PACKAGE = "messaging_devicekeypackage"
KEY_LOG = "messaging_chatkeytransparencyentry"
ROOM = "messaging_chatroom"
PARTICIPANT = "messaging_chatroomparticipant"
LEAF = "messaging_chatroomdeviceleaf"
REMOVAL = "messaging_pendingmemberremoval"
WELCOME = "messaging_chatwelcome"
ATTACHMENT = "messaging_chatattachment"
ATTACHMENT_TOKEN = "messaging_chatattachmenttoken"  # noqa: S105 (a table name)
VAULT = "messaging_encryptedkeyvault"
CHANNEL_POLICY = "messaging_safeguardingchannelpolicy"
REPORT = "messaging_chatsafeguardingreport"
EVIDENCE = "messaging_chatreportevidence"
REFERRAL = "messaging_safeguardingreferralrequest"
EXPORT = "messaging_safeguardingreferralexport"
AGREEMENT = "workspaces_crosscommitteelink"
EXPORT_TOKEN = "messaging_safeguardingreferraltoken"  # noqa: S105 (a table name)

ORDINARY_DAYS = 365
LONG_DAYS = 1095
# Set by the server for one transaction: the device a welcome is fetched for.
DEVICE_SETTING = "app.chat_device_id"
MEMBER_CHECK = "app_is_active_chat_member(uuid)"
PRESENCE_CHECK = "app_was_in_chat_room(uuid,timestamptz)"
LIVE_CHECK = "app_has_live_grant()"
_READER = "SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp"


def _sql(statement: str) -> str:
    for blank, value in _BLANKS.items():
        statement = statement.replace(f"@{blank}@", value)
    return statement


_BLANKS = {
    "ATTACHMENT": ATTACHMENT,
    "CHANNEL_POLICY": CHANNEL_POLICY,
    "DEVICE": DEVICE,
    "ENVELOPE": ENVELOPE,
    "KEY_LOG": KEY_LOG,
    "LEAF": LEAF,
    "LONG_DAYS": str(LONG_DAYS),
    "MONTHS_AHEAD": str(MONTHS_AHEAD),
    "PARTICIPANT": PARTICIPANT,
    "REMOVAL": REMOVAL,
    "ROOM": ROOM,
    "READER": _READER,
}
LOOKUPS = {
    LIVE_CHECK: _sql("""
    CREATE FUNCTION app_has_live_grant() RETURNS boolean
    LANGUAGE sql STABLE @READER@ AS $$
        SELECT EXISTS (
            SELECT 1 FROM public.identity_rolegrant chosen
            CROSS JOIN LATERAL public.app_live_grant_rows(ARRAY[chosen.role::text]) g
            WHERE chosen.id = public.app_active_grant_id() AND NOT g.is_resource_pinned)
    $$
    """),
    # Without a chosen grant that is still live there is nothing to join, so the answer is no.
    MEMBER_CHECK: _sql("""
    CREATE FUNCTION app_is_active_chat_member(target_room_id uuid) RETURNS boolean
    LANGUAGE sql STABLE @READER@ AS $$
        SELECT EXISTS (
            SELECT 1
            FROM public.identity_rolegrant chosen
            CROSS JOIN LATERAL public.app_live_grant_rows(ARRAY[chosen.role::text]) g
            JOIN public.messaging_chatroomparticipant p
                ON p.user_id = g.user_id AND p.via_scope_type = g.scope_type
                AND p.via_scope_id IS NOT DISTINCT FROM g.scope_id
            JOIN public.messaging_chatroom r ON r.id = p.room_id
            WHERE chosen.id = public.app_active_grant_id()
              AND p.room_id = target_room_id AND p.left_at IS NULL AND NOT g.is_resource_pinned
              AND (r.collaboration_link_id IS NULL OR p.via_scope_id = r.scope_id OR EXISTS (
                  SELECT 1 FROM public.workspaces_crosscommitteelink l
                  WHERE l.id = r.collaboration_link_id AND l.link_type = 'joint_channel' AND l.status = 'active'
                    AND l.expires_at > statement_timestamp()))
              AND (p.capacity <> 'beneficiary' OR r.beneficiary_id = ANY (public.app_own_beneficiary_ids()))
              AND (r.sensitivity_tier <> 'safeguarding' OR p.capacity IN ('beneficiary', 'guardian')
                   OR g.has_safeguarding_grant OR g.role = 'Safeguarding focal point'))
    $$
    """),
    PRESENCE_CHECK: _sql("""
    CREATE FUNCTION app_was_in_chat_room(target_room_id uuid, by_then timestamptz) RETURNS boolean
    LANGUAGE sql STABLE @READER@ AS $$
        SELECT EXISTS (
            SELECT 1 FROM public.messaging_chatroomparticipant p
            WHERE p.room_id = target_room_id AND p.user_id = public.app_actor_id() AND p.joined_at <= by_then)
    $$
    """),
}

# A concern that names nobody may be about anyone who had been in the room by then, so none of them reads it. Someone
# let in later was not there, or a manager could hide a report by adding whoever reads it.
_REPORT_READER = (
    f"reported_sender_id IS DISTINCT FROM {IS_ACTOR} AND (SELECT app_has_safeguarding_clearance(NULL)) "
    "AND (reported_sender_id IS NOT NULL OR room_id IS NULL OR NOT app_was_in_chat_room(room_id, created_at))"
)
_IN_ROOM = "app_is_active_chat_member(room_id)"
_OF_REPORT = through(REPORT, "report_id", "true")
READ = {
    DEVICE: f"user_id = {IS_ACTOR} AND (SELECT app_has_live_grant())",
    KEY_PACKAGE: through(DEVICE, "device_id", "true"),
    KEY_LOG: "(SELECT app_has_live_grant())",
    ROOM: "app_is_active_chat_member(id)",
    PARTICIPANT: _IN_ROOM,
    LEAF: _IN_ROOM,
    REMOVAL: _IN_ROOM,
    ENVELOPE: _IN_ROOM,
    ATTACHMENT: _IN_ROOM,
    WELCOME: f"user_id = {IS_ACTOR} AND device_id = "
    f"(SELECT NULLIF(current_setting('{DEVICE_SETTING}', true), '')::uuid) AND {_IN_ROOM}",
    VAULT: f"user_id = {IS_ACTOR} AND (SELECT app_has_live_grant())",
    CHANNEL_POLICY: "(SELECT app_has_safeguarding_clearance(NULL))",
    REPORT: _REPORT_READER,
    EVIDENCE: _OF_REPORT,
    REFERRAL: _OF_REPORT,
    EXPORT: _OF_REPORT,
}
CLOSED = (ATTACHMENT_TOKEN, EXPORT_TOKEN)
SECURED = [
    *(secure_table(table, [Policy("read", "SELECT", condition)]) for table, condition in READ.items()),
    *(secure_table(table, []) for table in CLOSED),
]
# The table of agreements lets its owner read it already.
OWNER_READS = [owner_reads_sql(table) for table in (ROOM, PARTICIPANT)]

FIXED = [
    fixed_columns(table, columns, name="fixed", even_for_the_system=True)
    for table, columns in {
        DEVICE: (
            "user_id",
            "identity_public_key_p256",
            "passkey_credential_id",
            "passkey_binding_signature",
            "enrolled_at",
        ),
        KEY_PACKAGE: ("device_id", "package", "is_last_resort", "uploaded_at", "not_after"),
        ROOM: (
            "mls_group_id",
            "room_kind",
            "scope_type",
            "scope_id",
            "collaboration_link_id",
            "sensitivity_tier",
            "beneficiary_id",
            "created_by_id",
            "created_at",
        ),
        PARTICIPANT: ("room_id", "user_id", "capacity", "via_scope_type", "via_scope_id", "added_by_id", "joined_at"),
        LEAF: ("room_id", "user_id", "device_id", "leaf_index", "added_epoch"),
        REMOVAL: ("room_id", "user_id", "device_id", "opened_at"),
        ATTACHMENT: ("room_id", "uploaded_by_id", "ciphertext_size", "ciphertext_sha256", "created_at"),
        CHANNEL_POLICY: ("minor_channel_policy", "dpia_reference", "proposed_by_id", "created_at"),
        REPORT: (
            "kind",
            "room_id",
            "reported_envelope_id",
            "reported_envelope_created_at",
            "reporter_id",
            "reported_sender_id",
            "beneficiary_id",
            "franking_verified",
            "sealed_transcript",
            "sealed_notes",
            "created_at",
        ),
        REFERRAL: ("report_id", "recipient", "takes_unscanned_files", "proposed_by_id", "created_at"),
    }.items()
]
# Kept whoever asks, because later records and other people's devices rely on them.
KEPT = (DEVICE, ROOM, PARTICIPANT, LEAF, REMOVAL, CHANNEL_POLICY, REPORT, EVIDENCE, REFERRAL, EXPORT_TOKEN)

ENVELOPE_KEYS = {
    "messaging_welcome_commit_exists": (WELCOME, "commit_envelope_id, commit_envelope_created_at"),
    "messaging_report_envelope_exists": (REPORT, "reported_envelope_id, reported_envelope_created_at"),
}
HOLDER_KEYS = {
    "messaging_leaf_holder_owns_device": (LEAF, "device_id, user_id"),
    "messaging_removal_holder_owns_device": (REMOVAL, "device_id, user_id"),
    "messaging_welcome_holder_owns_device": (WELCOME, "device_id, user_id"),
}

# An adult counts as an independent supervisor while they are in the room for that, are still cleared through the access
# that brought them in, and can read it: someone without a device in the encryption sees nothing.
SUPERVISORS = _sql("""
    CREATE FUNCTION messaging_supervisor_count(target_room_id uuid) RETURNS bigint
    LANGUAGE sql STABLE SET search_path = pg_catalog, public, pg_temp AS $$
        SELECT count(DISTINCT p.user_id) FROM @PARTICIPANT@ p
        JOIN identity_appuser u ON u.id = p.user_id
        JOIN @LEAF@ f ON f.room_id = p.room_id AND f.user_id = p.user_id AND f.removed_epoch IS NULL
        JOIN @DEVICE@ d ON d.id = f.device_id AND d.revoked_at IS NULL
        WHERE p.room_id = target_room_id AND p.left_at IS NULL AND p.capacity = 'supervisor'
          AND u.is_active AND u.deactivated_at IS NULL AND NOT u.recovery_pending
          AND EXISTS (
              SELECT 1 FROM identity_rolegrant g WHERE g.user_id = p.user_id AND g.revoked_at IS NULL
                AND NOT g.is_resource_pinned AND g.scope_type = p.via_scope_type
                AND g.scope_id IS NOT DISTINCT FROM p.via_scope_id
                AND g.valid_from <= statement_timestamp()
                AND (g.valid_until IS NULL OR g.valid_until > statement_timestamp())
                AND (g.has_safeguarding_grant OR g.role = 'Safeguarding focal point'))
    $$
""")
# Until a record is linked nobody knows how old a graduate is, whatever other access they hold. A role that ran out
# still says that they are one, also after the server closed it.
IS_MINOR_ACCOUNT = """
    CREATE FUNCTION messaging_is_minor_account(target_user_id uuid) RETURNS boolean
    LANGUAGE sql STABLE SET search_path = pg_catalog, public, pg_temp AS $$
        SELECT EXISTS (
            SELECT 1 FROM beneficiaries_beneficiary b
            WHERE b.user_id = target_user_id AND app_beneficiary_is_minor(b.id))
        OR (EXISTS (
                SELECT 1 FROM identity_rolegrant g
                WHERE g.user_id = target_user_id AND g.role IN ('Graduate', 'Selected graduate facilitator')
                  AND (g.revoked_at IS NULL OR g.valid_until <= g.revoked_at))
            AND NOT EXISTS (SELECT 1 FROM beneficiaries_beneficiary b WHERE b.user_id = target_user_id))
    $$
"""
# Erasing a record takes the account off it, so whoever takes part as the beneficiary counts by the room's record too.
HAS_MINOR = _sql("""
    CREATE FUNCTION messaging_has_minor(target_room_id uuid) RETURNS boolean
    LANGUAGE sql STABLE SET search_path = pg_catalog, public, pg_temp AS $$
        SELECT EXISTS (
            SELECT 1 FROM @PARTICIPANT@ p JOIN @ROOM@ r ON r.id = p.room_id
            WHERE p.room_id = target_room_id AND p.left_at IS NULL AND (
                messaging_is_minor_account(p.user_id)
                OR (p.capacity = 'beneficiary' AND app_beneficiary_is_minor(r.beneficiary_id))))
    $$
""")

GUARD_KEY_LOG = _sql("""
    SELECT e.sequence, e.entry_hash INTO latest FROM @KEY_LOG@ e ORDER BY e.sequence DESC LIMIT 1;
    PERFORM messaging_refuse_if(
        NEW.sequence <> COALESCE(latest.sequence, 0) + 1
        OR NEW.prev_entry_hash <> COALESCE(latest.entry_hash, decode(repeat('00', 32), 'hex')),
        'each entry of the key log follows the one before it');
""")
GUARD_ROOM = _sql("""
    PERFORM messaging_refuse_if(
        NEW.current_epoch NOT IN (OLD.current_epoch, OLD.current_epoch + 1)
        OR NEW.last_room_seq NOT IN (OLD.last_room_seq, OLD.last_room_seq + 1),
        'a room counts up one step at a time');
    PERFORM messaging_refuse_if(
        NOT NEW.heal_required AND EXISTS (
            SELECT 1 FROM @REMOVAL@ m WHERE m.room_id = NEW.id AND m.closed_at IS NULL),
        'a room is not healed while someone must still be removed');
""")
GUARD_PARTICIPANT = _sql("""
    IF TG_OP = 'UPDATE' THEN
        PERFORM messaging_refuse_if(
            OLD.left_at IS NOT NULL AND NEW.left_at IS DISTINCT FROM OLD.left_at, 'someone who left a room stays out');
        PERFORM messaging_refuse_if(NEW.last_read_seq < OLD.last_read_seq, 'what was read stays read');
    ELSE
        SELECT r.room_kind, r.beneficiary_id INTO place FROM @ROOM@ r WHERE r.id = NEW.room_id;
        PERFORM messaging_refuse_if(
            NOT EXISTS (
                SELECT 1 FROM identity_rolegrant g WHERE g.user_id = NEW.user_id AND g.revoked_at IS NULL
                  AND NOT g.is_resource_pinned AND g.scope_type = NEW.via_scope_type
                  AND g.scope_id IS NOT DISTINCT FROM NEW.via_scope_id),
            'people take part through access they hold');
        PERFORM messaging_refuse_if(
            NEW.capacity = 'supervisor' AND NOT EXISTS (
                SELECT 1 FROM identity_safeguardingappointmentapproval a
                WHERE a.target_user_id = NEW.user_id AND a.status = 'consumed'),
            'a supervisor was vetted and appointed');
        IF messaging_is_minor_account(NEW.user_id) THEN
            SELECT c.minor_channel_policy INTO policy FROM @CHANNEL_POLICY@ c WHERE c.status = 'active';
            PERFORM messaging_refuse_if(
                COALESCE(policy, 'guardian_only') <> 'two_adult_franked_e2ee'
                OR place.room_kind <> 'safeguarded_beneficiary' OR NEW.capacity <> 'beneficiary',
                'someone under eighteen does not take part here');
        END IF;
    END IF;
""")
GUARD_REMOVAL = _sql("""
    IF TG_OP = 'INSERT' THEN
        UPDATE @ROOM@ SET heal_required = true WHERE id = NEW.room_id;
    ELSE
        PERFORM messaging_refuse_if(OLD.closed_at IS NOT NULL, 'a removal that was carried out stays so');
    END IF;
""")
GUARD_ENVELOPE = _sql("""
    SELECT r.current_epoch, r.last_room_seq, r.heal_required, r.is_frozen_pending_supervisor INTO place
    FROM @ROOM@ r WHERE r.id = NEW.room_id FOR UPDATE;
    PERFORM messaging_refuse_if(NEW.room_seq <> place.last_room_seq, 'messages of a room are numbered in order');
    PERFORM messaging_refuse_if(
        NEW.server_created_at NOT BETWEEN clock_timestamp() - interval '5 minutes'
            AND clock_timestamp() + interval '5 minutes',
        'a message is stored when it arrives');
    PERFORM messaging_refuse_if(
        NOT EXISTS (
            SELECT 1 FROM @DEVICE@ d
            WHERE d.id = NEW.sender_device_id AND d.user_id = NEW.sender_user_id AND d.revoked_at IS NULL),
        'a message comes from an active device of its sender');
    PERFORM messaging_refuse_if(
        NOT EXISTS (
            SELECT 1 FROM @PARTICIPANT@ p
            WHERE p.room_id = NEW.room_id AND p.user_id = NEW.sender_user_id AND p.left_at IS NULL),
        'a message comes from someone in the room');
    PERFORM messaging_refuse_if(
        EXISTS (SELECT 1 FROM @REMOVAL@ m WHERE m.room_id = NEW.room_id AND m.closed_at IS NULL)
        AND (NEW.kind <> 'commit' OR EXISTS (
            SELECT 1 FROM @LEAF@ f
            WHERE f.room_id = NEW.room_id AND f.removed_epoch IS NULL AND f.device_id <> NEW.sender_device_id
              AND NOT EXISTS (
                  SELECT 1 FROM @REMOVAL@ m WHERE m.room_id = f.room_id AND m.closed_at IS NULL
                    AND m.user_id = f.user_id AND (m.device_id IS NULL OR m.device_id = f.device_id)))),
        'someone must be removed first');
    IF NEW.kind = 'commit' THEN
        PERFORM messaging_refuse_if(NEW.committed_epoch <> place.current_epoch, 'a commit leads to the next epoch');
    ELSE
        PERFORM messaging_refuse_if(
            place.heal_required OR place.is_frozen_pending_supervisor OR NEW.epoch <> place.current_epoch,
            'nobody writes in this room now');
        PERFORM messaging_refuse_if(
            cardinality(NEW.linked_attachment_ids) <> (
                SELECT count(*) FROM @ATTACHMENT@ a
                WHERE a.id = ANY (NEW.linked_attachment_ids) AND a.room_id = NEW.room_id
                  AND a.uploaded_by_id = NEW.sender_user_id AND a.status = 'stored'),
            'a message carries files its sender added to this room');
        PERFORM messaging_refuse_if(
            messaging_supervisor_count(NEW.room_id) < 2 AND messaging_has_minor(NEW.room_id),
            'two vetted adults watch over a room with a minor');
    END IF;
""")
GUARD_REPORT = """
    PERFORM messaging_refuse_if(OLD.status = 'closed', 'a closed report stays closed');
"""
# (table, trigger and function, events, variables, body)
GUARDS = [
    (KEY_LOG, "messaging_guard_key_log", "INSERT", "latest record;", GUARD_KEY_LOG),
    (ROOM, "messaging_guard_room", "UPDATE", "", GUARD_ROOM),
    (
        PARTICIPANT,
        "messaging_guard_participant",
        "INSERT OR UPDATE",
        "place record; policy text;",
        GUARD_PARTICIPANT,
    ),
    (REMOVAL, "messaging_guard_removal", "INSERT OR UPDATE", "", GUARD_REMOVAL),
    (ENVELOPE, "messaging_guard_envelope", "INSERT", "place record;", GUARD_ENVELOPE),
    (REPORT, "messaging_guard_report", "UPDATE", "", GUARD_REPORT),
]

# The general guard has checked who asks, the shortest time and a hold on the room. A room about a graduate is kept
# longer, and a hold on whoever wrote or on the graduate keeps the message as well.
PURGE_GUARD = _sql("""
    CREATE FUNCTION messaging_guard_envelope_purge() RETURNS trigger
    LANGUAGE plpgsql @READER@ AS $$
    DECLARE
        caller_system text := COALESCE(current_setting('app.is_system', true), '');
        place record;
        held boolean;
    BEGIN
        PERFORM set_config('app.is_system', 'on', true);
        SELECT r.room_kind, r.beneficiary_id INTO place FROM @ROOM@ r WHERE r.id = OLD.room_id;
        held := EXISTS (
            SELECT 1 FROM retention_legalhold h WHERE h.released_at IS NULL AND (
                (h.subject_kind = 'user' AND h.subject_id = OLD.sender_user_id)
                OR (h.subject_kind = 'beneficiary' AND h.subject_id IN (
                    SELECT same.id FROM beneficiaries_beneficiary own
                    JOIN beneficiaries_beneficiary same
                        ON COALESCE(same.merged_into_id, same.id) = COALESCE(own.merged_into_id, own.id)
                    WHERE own.id = place.beneficiary_id))));
        PERFORM set_config('app.is_system', caller_system, true);
        IF held OR (place.beneficiary_id IS NOT NULL
            AND OLD.server_created_at > now() - make_interval(days => @LONG_DAYS@))
        THEN
            RAISE EXCEPTION '% is append-only', TG_TABLE_NAME USING ERRCODE = '42501';
        END IF;
        RETURN OLD;
    END;
    $$
""")

APPEND_ONLY = [
    append_only_sql(KEY_LOG),
    append_only_sql(EXPORT),
    purgeable_append_only_sql(ENVELOPE, since="server_created_at", days=ORDINARY_DAYS, about=("chat_room", "room_id")),
]
# Runs as the server's own work, which alone may prepare months.
FIRST_MONTHS = _sql("""
DO $$
DECLARE
    caller_system text := COALESCE(current_setting('app.is_system', true), '');
BEGIN
    PERFORM set_config('app.is_system', 'on', true);
    PERFORM messaging_add_envelope_months(@MONTHS_AHEAD@);
    PERFORM set_config('app.is_system', caller_system, true);
END;
$$
""")

FORWARD_SQL = [
    refuse_if_sql("messaging_refuse_if"),
    *(statement for forward, _ in OWNER_READS for statement in forward),
    *LOOKUPS.values(),
    *(statement for signature in LOOKUPS for statement in restrict_function_sql(signature, ROOM)),
    SUPERVISORS,
    IS_MINOR_ACCOUNT,
    HAS_MINOR,
    *(
        f"ALTER TABLE {table} ADD CONSTRAINT {name} FOREIGN KEY ({columns}) "
        f"REFERENCES {ENVELOPE} (id, server_created_at) ON DELETE RESTRICT"
        for name, (table, columns) in ENVELOPE_KEYS.items()
    ),
    *(
        f"ALTER TABLE {table} ADD CONSTRAINT {name} FOREIGN KEY ({columns}) "
        f"REFERENCES {DEVICE} (id, user_id) ON DELETE RESTRICT"
        for name, (table, columns) in HOLDER_KEYS.items()
    ),
    *(statement for _, name, _, variables, body in GUARDS for statement in guard_sql(name, variables, body)),
    *(
        f"CREATE TRIGGER {name} BEFORE {events} ON {table} FOR EACH ROW EXECUTE FUNCTION {name}()"
        for table, name, events, _, _ in GUARDS
    ),
    PURGE_GUARD,
    "REVOKE ALL ON FUNCTION messaging_guard_envelope_purge() FROM PUBLIC",
    f"CREATE TRIGGER messaging_guard_envelope_purge BEFORE DELETE ON {ENVELOPE} "
    "FOR EACH ROW EXECUTE FUNCTION messaging_guard_envelope_purge()",
    *(
        f"CREATE TRIGGER {table}_no_delete BEFORE DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION app_refuse_change()"
        for table in KEPT
    ),
    *(statement for forward, _ in (*FIXED, *APPEND_ONLY, *SECURED) for statement in forward),
    CREATE_ADD_MONTHS,
    *restrict_function_sql(ADD_MONTHS, ENVELOPE),
    FIRST_MONTHS,
]
_DROP_MONTHS = _sql("""
DO $$
DECLARE
    part regclass;
BEGIN
    FOR part IN SELECT inhrelid::regclass FROM pg_inherits WHERE inhparent = '@ENVELOPE@'::regclass LOOP
        EXECUTE format('DROP TABLE %s', part);
    END LOOP;
END;
$$
""")
REVERSE_SQL = [
    f"DROP FUNCTION IF EXISTS {ADD_MONTHS}",
    *(statement for _, reverse in reversed((*FIXED, *APPEND_ONLY, *SECURED)) for statement in reverse),
    *(f"DROP TRIGGER IF EXISTS {table}_no_delete ON {table}" for table in KEPT),
    f"DROP TRIGGER IF EXISTS messaging_guard_envelope_purge ON {ENVELOPE}",
    "DROP FUNCTION IF EXISTS messaging_guard_envelope_purge()",
    *(f"DROP TRIGGER IF EXISTS {name} ON {table}" for table, name, _, _, _ in GUARDS),
    *(f"DROP FUNCTION IF EXISTS {name}()" for _, name, _, _, _ in GUARDS),
    *(
        f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {name}"
        for name, (table, _) in {**ENVELOPE_KEYS, **HOLDER_KEYS}.items()
    ),
    _DROP_MONTHS,
    "DROP FUNCTION IF EXISTS messaging_has_minor(uuid)",
    "DROP FUNCTION IF EXISTS messaging_is_minor_account(uuid)",
    "DROP FUNCTION IF EXISTS messaging_supervisor_count(uuid)",
    *(f"DROP FUNCTION IF EXISTS {signature}" for signature in LOOKUPS),
    *(statement for _, reverse in OWNER_READS for statement in reverse),
    "DROP FUNCTION IF EXISTS messaging_refuse_if(boolean, text)",
]

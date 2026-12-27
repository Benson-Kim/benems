"""Who may read a committee's records, and what its rows must satisfy whichever code writes them.

A committee opens to the people on it. The people who oversee committees see that an ordinary one exists and who
sits on it, and never its motions or votes. A safeguarding committee opens only to a grant that clears it.

What one committee shares with another is looked up from links that name the record itself. The lookup of a person's
own committees never reads those links, so a committee that was shown something cannot show it on.

A database that has been migrated already ran these statements, so changing them takes a migration of its own.
"""

from __future__ import annotations

from apps.platform.db.append_only import append_only_sql
from apps.platform.db.guards import guard_sql, refuse_if_sql
from apps.platform.db.row_policies import (
    Policy,
    fixed_columns,
    holds_org_wide,
    owner_reads_sql,
    restrict_function_sql,
    role_array,
    secure_table,
    through,
)

WORKSPACE = "workspaces_committeeworkspace"
MEMBERSHIP = "workspaces_committeemembership"
PIN = "workspaces_resourcepin"
LINK = "workspaces_crosscommitteelink"
RECUSAL = "workspaces_committeeconflictrecusal"
MOTION = "workspaces_committeemotion"
VOTE = "workspaces_committeevote"
WINDOW = "workspaces_schoolactivitywindow"
CONTACT = "workspaces_beneficiarycontactload"
TABLES = (WORKSPACE, MEMBERSHIP, PIN, LINK, RECUSAL, MOTION, VOTE, WINDOW, CONTACT)

# Fixed copies of the policy's role sets, so an applied migration never changes meaning; tests compare them.
WORKERS = ("Committee member", "Finance officer", "Finance approver")
MEMBERS = (*WORKERS, "Committee observer")
OVERSEERS = ("System Admin", "Access administrator", "Leadership coordinator")
COOLDOWN_DAYS = 14
SMALLEST_GROUP = 5
BUSY_INDEX = "workspaces_window_busy_idx"

_BLANKS = {
    "@DEFINER@": "LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp",
    "@WORKERS@": role_array(WORKERS),
    "@COOLDOWN@": str(COOLDOWN_DAYS),
    "@SMALLEST@": str(SMALLEST_GROUP),
}


def _filled_in(statement: str) -> str:
    for blank, value in _BLANKS.items():
        statement = statement.replace(blank, value)
    return statement


_LOOKUPS = {
    # Kept apart from the parent's clearance: a grant that clears a committee does not clear its working groups.
    "app_working_groups_under(uuid[], boolean)": """
    CREATE FUNCTION app_working_groups_under(board_ids uuid[], clears_safeguarding boolean) RETURNS uuid[]
    @DEFINER@ AS $$
        SELECT ARRAY(
            SELECT w.id FROM workspaces_committeeworkspace w
            WHERE w.parent_workspace_id = ANY (board_ids)
              AND (clears_safeguarding OR NOT w.is_safeguarding_compartment))
    $$
    """,
    "app_direct_committee_ids(text[])": """
    CREATE FUNCTION app_direct_committee_ids(roles text[]) RETURNS uuid[]
    @DEFINER@ AS $$
        SELECT ARRAY(
            SELECT g.scope_id FROM app_live_grant_rows(roles) g
            LEFT JOIN workspaces_committeeworkspace w ON w.id = g.scope_id
            WHERE g.scope_type = 'COMMITTEE' AND NOT g.is_resource_pinned
              AND (g.has_safeguarding_grant OR NOT COALESCE(w.is_safeguarding_compartment, false))
            UNION
            SELECT unnest(app_working_groups_under(ARRAY(
                SELECT g.scope_id FROM app_live_grant_rows(roles) g
                WHERE g.scope_type = 'COMMITTEE' AND NOT g.is_resource_pinned AND g.include_descendants), false)))
    $$
    """,
    "app_shared_resource_ids(text, text[])": """
    CREATE FUNCTION app_shared_resource_ids(target_resource_type text, roles text[]) RETURNS uuid[]
    @DEFINER@ AS $$
        SELECT ARRAY(
            SELECT l.resource_id FROM workspaces_crosscommitteelink l
            JOIN workspaces_committeeworkspace s ON s.id = l.source_committee_id AND s.archived_at IS NULL
            WHERE l.status = 'active' AND l.link_type = 'resource' AND l.resource_type = target_resource_type
              AND l.expires_at > statement_timestamp()
              AND l.target_committee_id = ANY (app_direct_committee_ids(roles)))
    $$
    """,
    # Counts only, and nothing at all for someone who plans no contacts or asks about too few people. Every count is
    # of active people: unknown ids and archived records are nobody, and a merged duplicate is the person kept.
    "app_check_beneficiary_load(uuid[], date)": """
    CREATE FUNCTION app_check_beneficiary_load(target_beneficiary_ids uuid[], proposed_date date)
    RETURNS TABLE (total_checked integer, in_cooldown_count integer, next_clear_date date)
    @DEFINER@ AS $$
        WITH people AS (
            SELECT DISTINCT kept.id
            FROM beneficiaries_beneficiary b
            JOIN beneficiaries_beneficiary kept ON kept.id = COALESCE(b.merged_into_id, b.id)
            WHERE b.id = ANY (target_beneficiary_ids) AND kept.archived_at IS NULL),
        latest AS (
            SELECT p.id, max(c.contact_on) AS contact_on
            FROM people p
            JOIN workspaces_beneficiarycontactload c ON c.beneficiary_id = p.id
            WHERE c.contact_on > proposed_date - @COOLDOWN@ AND c.contact_on < proposed_date + @COOLDOWN@
            GROUP BY p.id)
        SELECT (SELECT count(*) FROM people)::integer, (SELECT count(*) FROM latest)::integer,
               (SELECT max(l.contact_on) + @COOLDOWN@ FROM latest l)
        WHERE cardinality(app_direct_committee_ids(@WORKERS@)) > 0
          AND (SELECT count(*) FROM people) >= @SMALLEST@
    $$
    """,
}
LOOKUPS = {signature: _filled_in(statement) for signature, statement in _LOOKUPS.items()}

_MEMBER_OF = f"ANY ((SELECT app_direct_committee_ids({role_array(MEMBERS)}))::uuid[])"
_IS_GUEST = "(SELECT EXISTS (SELECT 1 FROM app_live_grant_rows(ARRAY['External guest'])))"


def _shown(kind: str) -> str:
    """Shared with one of the person's committees, or pinned to their guest access."""
    return (
        f"id = ANY ((SELECT app_shared_resource_ids('{kind}', {role_array(MEMBERS)}))::uuid[]) "
        f"OR ({_IS_GUEST} AND app_has_resource_pin('{kind}', id))"
    )


READ = {
    WORKSPACE: f"""
        (NOT is_safeguarding_compartment AND ({holds_org_wide(OVERSEERS)} OR id = {_MEMBER_OF}))
        OR (is_safeguarding_compartment AND app_has_safeguarding_clearance(id))
    """,
    MEMBERSHIP: through(WORKSPACE, "workspace_id", "true"),
    PIN: f"workspace_id = {_MEMBER_OF} OR (grant_id = (SELECT app_active_grant_id()) AND {_IS_GUEST})",
    # Until the committee that owns the record has approved it, a proposal is its own affair.
    LINK: f"source_committee_id = {_MEMBER_OF} "
    f"OR (target_committee_id = {_MEMBER_OF} AND approved_by_source_id IS NOT NULL)",
    RECUSAL: f"workspace_id = {_MEMBER_OF}",
    MOTION: f"workspace_id = {_MEMBER_OF} OR {_shown('committee_motion')}",
    VOTE: f"workspace_id = {_MEMBER_OF}",
    WINDOW: f"workspace_id = {_MEMBER_OF} OR {_shown('school_activity_window')}",
    CONTACT: f"workspace_id = {_MEMBER_OF}",
}
SECURED = [secure_table(table, [Policy("read", "SELECT", condition)]) for table, condition in READ.items()]
OWNER_READS = [owner_reads_sql(table) for table in TABLES]

FIXED = [
    fixed_columns(table, columns, name="fixed", even_for_the_system=True)
    for table, columns in {
        WORKSPACE: (
            "id",
            "scope_kind",
            "governance_kind",
            "parent_workspace_id",
            "is_safeguarding_compartment",
            "created_at",
        ),
        MEMBERSHIP: (
            "role_grant_id",
            "user_id",
            "workspace_id",
            "scope_kind",
            "office",
            "voting_member",
            "appointed_by_id",
            "seconded_by_id",
            "created_at",
        ),
        PIN: (
            "grant_id",
            "workspace_id",
            "resource_type",
            "resource_id",
            "access_mode",
            "pinned_by_id",
            "expires_at",
            "created_at",
        ),
        LINK: (
            "link_type",
            "source_committee_id",
            "target_committee_id",
            "resource_type",
            "resource_id",
            "proposed_by_id",
            "created_at",
            "expires_at",
        ),
        RECUSAL: ("workspace_id", "motion_id", "user_id", "declared_by_id", "created_at"),
        MOTION: ("workspace_id", "category", "threshold", "moved_by_id", "created_at"),
        WINDOW: ("workspace_id", "school_id", "created_by_id", "created_at"),
        CONTACT: ("workspace_id", "channel", "contact_on", "recorded_by_id", "created_at"),
    }.items()
]
KEYS = {
    "workspaces_workspace_scope_registered": (
        WORKSPACE,
        "(id, scope_kind) REFERENCES identity_scopenode (id, kind)",
    ),
    "workspaces_membership_matches_grant": (
        MEMBERSHIP,
        "(role_grant_id, user_id, workspace_id, scope_kind) "
        "REFERENCES identity_rolegrant (id, user_id, scope_id, scope_type)",
    ),
    "workspaces_vote_in_motion_workspace": (
        VOTE,
        "(motion_id, workspace_id) REFERENCES workspaces_committeemotion (id, workspace_id)",
    ),
    "workspaces_recusal_in_motion_workspace": (
        RECUSAL,
        "(motion_id, workspace_id) REFERENCES workspaces_committeemotion (id, workspace_id)",
    ),
}

OWNS_RESOURCE = """
    CREATE FUNCTION workspaces_owns_resource(committee uuid, kind text, resource uuid) RETURNS boolean
    LANGUAGE sql STABLE SET search_path = pg_catalog, public, pg_temp AS $$
        SELECT CASE kind
            WHEN 'committee_motion' THEN EXISTS (
                SELECT 1 FROM workspaces_committeemotion m WHERE m.id = resource AND m.workspace_id = committee)
            WHEN 'school_activity_window' THEN EXISTS (
                SELECT 1 FROM workspaces_schoolactivitywindow s WHERE s.id = resource AND s.workspace_id = committee)
            ELSE false
        END
    $$
"""
# People whose vote counts: on the committee, entitled to vote, still holding the access, and not recused. Someone who
# changed office since they voted is still one of them.
VOTERS = """
    CREATE FUNCTION workspaces_may_vote(membership uuid, motion uuid) RETURNS boolean
    LANGUAGE sql STABLE SET search_path = pg_catalog, public, pg_temp AS $$
        SELECT EXISTS (
            SELECT 1 FROM workspaces_committeemembership cast_from
            JOIN workspaces_committeemembership m
                ON m.workspace_id = cast_from.workspace_id AND m.user_id = cast_from.user_id
            JOIN workspaces_committeemotion o ON o.id = motion AND o.workspace_id = m.workspace_id
            JOIN identity_rolegrant g ON g.id = m.role_grant_id
            JOIN identity_appuser u ON u.id = m.user_id
            WHERE cast_from.id = membership AND m.ended_at IS NULL AND m.voting_member
              AND g.revoked_at IS NULL AND g.valid_from <= statement_timestamp()
              AND (g.valid_until IS NULL OR g.valid_until > statement_timestamp())
              AND u.is_active AND u.deactivated_at IS NULL AND NOT u.recovery_pending
              AND NOT EXISTS (
                  SELECT 1 FROM workspaces_committeeconflictrecusal r
                  WHERE r.motion_id = motion AND r.user_id = m.user_id))
    $$
"""

GUARD_DEPTH = """
    IF NEW.kind = 'COMMITTEE' AND NEW.parent_id IS NOT NULL THEN
        SELECT p.parent_id INTO above FROM identity_scopenode p WHERE p.id = NEW.parent_id FOR SHARE;
        PERFORM workspaces_refuse_if(above IS NOT NULL, 'a working group has no working groups of its own');
        PERFORM workspaces_refuse_if(
            EXISTS (SELECT 1 FROM identity_scopenode c WHERE c.parent_id = NEW.id),
            'a working group has no working groups of its own');
    END IF;
"""
GUARD_WORKSPACE = """
    PERFORM workspaces_refuse_if(
        NOT EXISTS (
            SELECT 1 FROM identity_scopenode n
            WHERE n.id = NEW.id AND n.kind = 'COMMITTEE' AND n.parent_id IS NOT DISTINCT FROM NEW.parent_workspace_id),
        'a committee is registered where it belongs');
    PERFORM workspaces_refuse_if(
        NOT NEW.is_safeguarding_compartment AND EXISTS (
            SELECT 1 FROM workspaces_committeeworkspace p
            WHERE p.id = NEW.parent_workspace_id AND p.is_safeguarding_compartment),
        'a working group of a safeguarding committee handles safeguarding too');
"""
GUARD_MEMBERSHIP = """
    IF TG_OP = 'UPDATE' THEN
        PERFORM workspaces_refuse_if(
            OLD.ended_at IS NOT NULL AND NEW.ended_at IS DISTINCT FROM OLD.ended_at, 'a term of office ends once');
    ELSE
        SELECT g.role, g.is_resource_pinned, g.has_safeguarding_grant, g.revoked_at INTO held
        FROM identity_rolegrant g WHERE g.id = NEW.role_grant_id;
        SELECT w.is_safeguarding_compartment INTO compartment
        FROM workspaces_committeeworkspace w WHERE w.id = NEW.workspace_id;
        PERFORM workspaces_refuse_if(
            held.is_resource_pinned OR held.revoked_at IS NOT NULL
            OR (compartment AND NOT held.has_safeguarding_grant)
            OR NOT CASE NEW.office
                WHEN 'observer' THEN held.role = 'Committee observer'
                WHEN 'treasurer' THEN held.role IN ('Finance officer', 'Committee member')
                WHEN 'approver' THEN held.role IN ('Finance approver', 'Committee member')
                ELSE held.role = 'Committee member' END,
            'an office is held with the access that fits it');
    END IF;
"""
GUARD_PIN = """
    IF TG_OP = 'UPDATE' THEN
        PERFORM workspaces_refuse_if(
            OLD.revoked_at IS NOT NULL AND NEW.revoked_at IS DISTINCT FROM OLD.revoked_at,
            'a withdrawn invitation stays withdrawn');
    ELSE
        PERFORM workspaces_refuse_if(
            NOT EXISTS (
                SELECT 1 FROM identity_rolegrant g
                JOIN workspaces_committeeworkspace w ON w.id = g.scope_id AND NOT w.is_safeguarding_compartment
                WHERE g.id = NEW.grant_id AND g.scope_type = 'COMMITTEE' AND g.scope_id = NEW.workspace_id
                  AND g.role = 'External guest' AND g.is_resource_pinned AND NEW.expires_at <= g.valid_until),
            'a guest sees records of the committee that invited them');
        PERFORM workspaces_refuse_if(
            NOT EXISTS (
                SELECT 1 FROM workspaces_committeemembership m
                WHERE m.workspace_id = NEW.workspace_id AND m.user_id = NEW.pinned_by_id
                  AND m.office = 'chair' AND m.ended_at IS NULL),
            'only the chair shows a record to a guest');
        PERFORM workspaces_refuse_if(
            NOT workspaces_owns_resource(NEW.workspace_id, NEW.resource_type, NEW.resource_id),
            'a committee shows only its own records');
    END IF;
"""
GUARD_LINK = """
    IF TG_OP = 'INSERT' THEN
        PERFORM workspaces_refuse_if(NEW.status <> 'proposed', 'sharing starts as a proposal');
    ELSE
        PERFORM workspaces_refuse_if(OLD.status = 'revoked' AND NEW.status <> 'revoked', 'ended sharing stays ended');
        PERFORM workspaces_refuse_if(
            NEW.status <> OLD.status AND (OLD.status, NEW.status) NOT IN (
                ('proposed', 'source_approved'), ('source_approved', 'active'),
                ('proposed', 'revoked'), ('source_approved', 'revoked'), ('active', 'revoked')),
            'sharing cannot take that step');
    END IF;
"""
GUARD_LINK_SAFEGUARDING = """
    PERFORM workspaces_refuse_if(
        (SELECT count(DISTINCT w.is_safeguarding_compartment) FROM workspaces_committeeworkspace w
         WHERE w.id IN (NEW.source_committee_id, NEW.target_committee_id)) <> 1,
        'a safeguarding committee shares only with another one');
"""
GUARD_LINK_OWNERSHIP = """
    PERFORM workspaces_refuse_if(
        NEW.link_type = 'resource'
        AND NOT workspaces_owns_resource(NEW.source_committee_id, NEW.resource_type, NEW.resource_id),
        'a committee shares only its own records');
"""
GUARD_MOTION = """
    IF TG_OP = 'INSERT' THEN
        PERFORM workspaces_refuse_if(NEW.status <> 'open', 'a motion starts open');
    ELSIF OLD.status <> 'open' THEN
        PERFORM workspaces_refuse_if(
            ROW(NEW.status, NEW.finalized_by_id, NEW.finalized_at, NEW.votes_for, NEW.votes_against,
                NEW.votes_abstained)
                IS DISTINCT FROM ROW(OLD.status, OLD.finalized_by_id, OLD.finalized_at, OLD.votes_for,
                    OLD.votes_against, OLD.votes_abstained),
            'a decided motion stays decided');
    ELSIF NEW.status IN ('adopted', 'rejected') THEN
        SELECT w.quorum_count, w.requires_dual_control_finance INTO rules
        FROM workspaces_committeeworkspace w WHERE w.id = NEW.workspace_id;
        SELECT count(*) FILTER (WHERE v.choice = 'for') AS in_favour,
               count(*) FILTER (WHERE v.choice = 'against') AS against,
               count(*) FILTER (WHERE v.choice = 'abstain') AS abstained,
               count(*) AS voted INTO tally
        FROM workspaces_committeevote v
        WHERE v.motion_id = NEW.id AND workspaces_may_vote(v.membership_id, v.motion_id);
        PERFORM workspaces_refuse_if(
            ROW(NEW.votes_for, NEW.votes_against, NEW.votes_abstained)
                IS DISTINCT FROM ROW(tally.in_favour, tally.against, tally.abstained),
            'a decision records the votes that count');
        PERFORM workspaces_refuse_if(tally.voted < rules.quorum_count, 'too few members voted');
        carried := CASE NEW.threshold
            WHEN 'two_thirds' THEN tally.in_favour > 0 AND tally.in_favour >= 2 * tally.against
            ELSE tally.in_favour > tally.against END;
        PERFORM workspaces_refuse_if(carried <> (NEW.status = 'adopted'), 'the votes decide a motion');
        PERFORM workspaces_refuse_if(
            NEW.category = 'finance' AND rules.requires_dual_control_finance
            AND NEW.finalized_by_id = NEW.moved_by_id,
            'a second person closes a vote about money');
    END IF;
    IF TG_OP = 'UPDATE' THEN
        PERFORM workspaces_refuse_if(
            OLD.status = 'open' AND NEW.status <> 'open' AND EXISTS (
                SELECT 1 FROM workspaces_committeeconflictrecusal r
                WHERE r.motion_id = NEW.id AND r.user_id = NEW.finalized_by_id),
            'someone who stood aside does not end the vote');
    END IF;
"""
GUARD_VOTE = """
    PERFORM workspaces_refuse_if(
        (SELECT o.status FROM workspaces_committeemotion o WHERE o.id = NEW.motion_id FOR SHARE)
            IS DISTINCT FROM 'open',
        'this vote is closed');
    PERFORM workspaces_refuse_if(
        NEW.voter_id IS DISTINCT FROM app_actor_id() OR NOT EXISTS (
            SELECT 1 FROM workspaces_committeemembership m WHERE m.id = NEW.membership_id
                AND m.user_id = NEW.voter_id AND m.ended_at IS NULL),
        'people cast their own vote');
    PERFORM workspaces_refuse_if(
        NOT workspaces_may_vote(NEW.membership_id, NEW.motion_id), 'only entitled members vote');
"""
GUARD_RECUSAL = """
    PERFORM workspaces_refuse_if(
        (SELECT o.status FROM workspaces_committeemotion o WHERE o.id = NEW.motion_id FOR NO KEY UPDATE)
            IS DISTINCT FROM 'open',
        'this vote is closed');
    PERFORM workspaces_refuse_if(
        NEW.declared_by_id <> NEW.user_id AND EXISTS (
            SELECT 1 FROM workspaces_committeevote v
            WHERE v.motion_id = NEW.motion_id AND v.voter_id = NEW.user_id),
        'people take back only their own vote');
    PERFORM workspaces_refuse_if(
        NEW.declared_by_id <> NEW.user_id AND EXISTS (
            SELECT 1 FROM workspaces_committeeconflictrecusal r
            WHERE r.motion_id = NEW.motion_id AND r.user_id = NEW.declared_by_id),
        'someone who stood aside names nobody else');
"""
NO_SAFEGUARDING = """
    PERFORM workspaces_refuse_if(
        (SELECT w.is_safeguarding_compartment FROM workspaces_committeeworkspace w WHERE w.id = NEW.workspace_id),
        'this committee does not use the shared calendar');
"""

# (table, trigger and function, events, variables, body)
GUARDS = [
    (
        "identity_scopenode",
        "workspaces_guard_committee_depth",
        "INSERT OR UPDATE",
        "above uuid;",
        GUARD_DEPTH,
    ),
    (WORKSPACE, "workspaces_guard_workspace", "INSERT", "", GUARD_WORKSPACE),
    (
        MEMBERSHIP,
        "workspaces_guard_membership",
        "INSERT OR UPDATE",
        "held record; compartment boolean;",
        GUARD_MEMBERSHIP,
    ),
    (PIN, "workspaces_guard_pin", "INSERT OR UPDATE", "", GUARD_PIN),
    (LINK, "workspaces_guard_link", "INSERT OR UPDATE", "", GUARD_LINK),
    (LINK, "workspaces_guard_collab_safeguarding", "INSERT OR UPDATE", "", GUARD_LINK_SAFEGUARDING),
    (LINK, "workspaces_guard_collab_ownership", "INSERT OR UPDATE", "", GUARD_LINK_OWNERSHIP),
    (
        MOTION,
        "workspaces_guard_motion_quorum",
        "INSERT OR UPDATE",
        "rules record; tally record; carried boolean;",
        GUARD_MOTION,
    ),
    (VOTE, "workspaces_guard_vote", "INSERT", "", GUARD_VOTE),
    (RECUSAL, "workspaces_guard_recusal", "INSERT", "", GUARD_RECUSAL),
    (WINDOW, "workspaces_guard_schoolwindow_no_safeguarding", "INSERT OR UPDATE", "", NO_SAFEGUARDING),
    (CONTACT, "workspaces_guard_contactload_no_safeguarding", "INSERT OR UPDATE", "", NO_SAFEGUARDING),
]
# A committee's records are never deleted, whoever asks.
KEPT = tuple(table for table in TABLES if table != VOTE)
APPEND_ONLY = append_only_sql(VOTE)

FORWARD_SQL = [
    "CREATE EXTENSION IF NOT EXISTS btree_gist",
    refuse_if_sql("workspaces_refuse_if"),
    *(statement for forward, _ in OWNER_READS for statement in forward),
    *LOOKUPS.values(),
    *(statement for signature in LOOKUPS for statement in restrict_function_sql(signature, WORKSPACE)),
    OWNS_RESOURCE,
    VOTERS,
    *(
        f"ALTER TABLE {table} ADD CONSTRAINT {name} FOREIGN KEY {key} ON DELETE RESTRICT"
        for name, (table, key) in KEYS.items()
    ),
    f"CREATE INDEX {BUSY_INDEX} ON {WINDOW} USING gist (school_id, tstzrange(starts_at, ends_at, '[)')) "
    "WHERE state <> 'cancelled'",
    *(statement for _, name, _, variables, body in GUARDS for statement in guard_sql(name, variables, body)),
    *(
        f"CREATE TRIGGER {name} BEFORE {events} ON {table} FOR EACH ROW EXECUTE FUNCTION {name}()"
        for table, name, events, _, _ in GUARDS
    ),
    *(
        f"CREATE TRIGGER {table}_no_delete BEFORE DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION app_refuse_change()"
        for table in KEPT
    ),
    *(statement for forward, _ in (*FIXED, APPEND_ONLY, *SECURED) for statement in forward),
]
# The extension stays: other tables may use it.
REVERSE_SQL = [
    *(statement for _, reverse in (*SECURED, APPEND_ONLY, *FIXED) for statement in reverse),
    *(f"DROP TRIGGER IF EXISTS {table}_no_delete ON {table}" for table in KEPT),
    *(f"DROP TRIGGER IF EXISTS {name} ON {table}" for table, name, _, _, _ in GUARDS),
    *(f"DROP FUNCTION IF EXISTS {name}()" for _, name, _, _, _ in GUARDS),
    f"DROP INDEX IF EXISTS {BUSY_INDEX}",
    *(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {name}" for name, (table, _) in KEYS.items()),
    "DROP FUNCTION IF EXISTS workspaces_may_vote(uuid, uuid)",
    "DROP FUNCTION IF EXISTS workspaces_owns_resource(uuid, text, uuid)",
    *(f"DROP FUNCTION IF EXISTS {signature}" for signature in reversed(LOOKUPS)),
    *(statement for _, reverse in OWNER_READS for statement in reverse),
    "DROP FUNCTION IF EXISTS workspaces_refuse_if(boolean, text)",
]

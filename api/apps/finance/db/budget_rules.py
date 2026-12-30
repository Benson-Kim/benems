"""Who may read committee budgets, and what their rows must satisfy whichever code writes them.

A budget opens to its own committee, to a committee it was shared with by name, and to the people who keep the
organization's money, unless the committee handles safeguarding. Sharing a budget shows its lines. What was promised
under them, moved between them or allowed on top stays with the committee and the keepers.

People only read here. The server writes with system rights after it has checked the seat of whoever acts, and the
guards check that seat again, because money moves on it.

The totals on a line and on a pool are kept so that a ceiling is checked by reading one row. They are compared with
the records behind them when a transaction commits.

A database that has been migrated already ran these statements, so changing them takes a migration of its own.
"""

from __future__ import annotations

from apps.platform.db.append_only import append_only_sql
from apps.platform.db.guards import guard_sql
from apps.platform.db.row_policies import (
    Policy,
    fixed_columns,
    holds_org_wide,
    role_array,
    secure_table,
    through,
)
from apps.workspaces.db.row_access import MEMBERS, OWNS_RESOURCE

POOL = "finance_fundpool"
EVENT_LINE = "finance_eventbudgetline"
BUDGET = "finance_budget"
LINE = "finance_budgetline"
OVERRIDE = "finance_budgetvarianceoverrideapproval"
VIREMENT = "finance_budgetvirement"
ENCUMBRANCE = "finance_budgetencumbrance"
STEP = "finance_encumbranceevent"
JOURNAL_LINE = "finance_journalline"
EXCHANGE = "finance_fxconversiontransfer"
WORKSPACE = "workspaces_committeeworkspace"
WITHDRAWAL = "finance_fundpoolwithdrawal"
TABLES = (BUDGET, LINE, OVERRIDE, VIREMENT, ENCUMBRANCE, STEP)

# Fixed copies, so an applied migration never changes meaning; tests compare them with the policy and the domain.
KEEPERS = ("System Admin", "Leadership coordinator")
BPS = 10_000
MAX_VARIANCE_BPS = 1_500
MAX_MINOR_VIREMENT_BPS = 1_000

_MEMBER_OF = f"ANY ((SELECT app_direct_committee_ids({role_array(MEMBERS)}))::uuid[])"
_SHARED = f"ANY ((SELECT app_shared_resource_ids('finance_budget', {role_array(MEMBERS)}))::uuid[])"


def _kept(column: str) -> str:
    """For the keepers of the organization's money: committees that do not handle safeguarding."""
    return f"({holds_org_wide(KEEPERS)} AND {through(WORKSPACE, column, 'NOT parent.is_safeguarding_compartment')})"


_OWN_LINE = f"""
    EXISTS (
        SELECT 1 FROM finance_budgetline l JOIN finance_budget b ON b.id = l.budget_id
        WHERE l.id = budget_line_id AND (b.workspace_id = {_MEMBER_OF} OR {_kept("b.workspace_id")}))
"""  # noqa: S608
READ = {
    BUDGET: f"workspace_id = {_MEMBER_OF} OR id = {_SHARED} OR {_kept('workspace_id')}",
    LINE: through(BUDGET, "budget_id", "true"),
    OVERRIDE: _OWN_LINE,
    # The other committee hears of a move once the committee that gives the money up has agreed to it.
    VIREMENT: f"""
        source_workspace_id = {_MEMBER_OF}
        OR (target_workspace_id = {_MEMBER_OF} AND approved_by_id IS NOT NULL)
        OR ({_kept("source_workspace_id")} AND {_kept("target_workspace_id")})
    """,
    ENCUMBRANCE: f"""
        {_OWN_LINE} AND (source_type <> 'SAFEGUARDING_CASE' OR (SELECT app_is_safeguarding_cleared()))
    """,
    STEP: through(ENCUMBRANCE, "encumbrance_id", "true"),
}
SECURED = [secure_table(table, [Policy("read", "SELECT", condition)]) for table, condition in READ.items()]

# (table, name, columns, target table, target columns)
COMPOSITE_KEYS = [
    (LINE, "finance_budgetline_in_the_budgets_currency", "budget_id, currency", BUDGET, "id, currency"),
    (ENCUMBRANCE, "finance_encumbrance_in_the_lines_currency", "budget_line_id, currency", LINE, "id, currency"),
    (ENCUMBRANCE, "finance_encumbrance_in_the_pools_currency", "fund_pool_id, currency", POOL, "id, currency"),
    (EVENT_LINE, "finance_eventline_in_its_ceilings_currency", "governance_line_id, currency", LINE, "id, currency"),
]
# Multiplying two amounts can pass what one column holds, so these compare as numbers without a limit.
CHECKS = [
    (
        LINE,
        "finance_budgetline_overrides_within_limit",
        f"variance_override_minor::numeric * {BPS} <= approved_minor::numeric * {MAX_VARIANCE_BPS}",
    )
]
INDEXES = {
    "idx_finance_encumbrance_active_line": f"{ENCUMBRANCE} (budget_line_id)",
    "idx_finance_encumbrance_active_pool": f"{ENCUMBRANCE} (fund_pool_id)",
}
# Rows whose totals change with every payment: room on the page keeps those changes out of the indexes.
STORAGE = {
    POOL: ("fillfactor = 85", "autovacuum_vacuum_scale_factor = 0.02"),
    LINE: ("fillfactor = 85",),
    ENCUMBRANCE: ("fillfactor = 85",),
}

FIXED = [
    fixed_columns(table, columns, name=name, even_for_the_system=True)
    for table, name, columns in (
        (
            POOL,
            "fixed_restriction",
            (
                "asset_account_id",
                "restriction_kind",
                "allowed_committee_ids",
                "allowed_categories",
                "max_admin_overhead_bps",
                "available_from",
                "restriction_expires_on",
            ),
        ),
        (BUDGET, "fixed", ("id", "workspace_id", "hierarchy_level", "currency", "prepared_by_id", "created_at")),
        (
            LINE,
            "fixed",
            (
                "id",
                "budget_id",
                "position",
                "category",
                "description",
                "currency",
                "is_admin_overhead",
                "original_approved_minor",
                "created_at",
            ),
        ),
        (OVERRIDE, "fixed", ("id", "budget_line_id", "amount_minor", "reason", "requested_by_id", "created_at")),
        (
            VIREMENT,
            "fixed",
            (
                "id",
                "source_line_id",
                "target_line_id",
                "source_workspace_id",
                "target_workspace_id",
                "amount_minor",
                "reason",
                "proposed_by_id",
                "created_at",
            ),
        ),
        (
            ENCUMBRANCE,
            "fixed",
            (
                "id",
                "budget_line_id",
                "fund_pool_id",
                "currency",
                "source_type",
                "source_id",
                "description",
                "original_minor",
                "created_by_id",
                "created_at",
            ),
        ),
    )
]

OWNS_WITH_BUDGETS = OWNS_RESOURCE.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION").replace(
    "            ELSE false",
    """            WHEN 'finance_budget' THEN EXISTS (
                SELECT 1 FROM finance_budget b WHERE b.id = resource AND b.workspace_id = committee)
            WHEN 'finance_donor_grant' THEN false
            ELSE false""",
)
OWNS_WITHOUT_BUDGETS = OWNS_RESOURCE.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION")

HOLDS_OFFICE = """
    CREATE FUNCTION finance_holds_office(committee uuid, person uuid, offices text[]) RETURNS boolean
    LANGUAGE sql STABLE SET search_path = pg_catalog, public, pg_temp AS $$
        SELECT EXISTS (
            SELECT 1 FROM workspaces_committeemembership m
            JOIN identity_rolegrant g ON g.id = m.role_grant_id
            WHERE m.workspace_id = committee AND m.user_id = person AND m.office = ANY (offices)
              AND m.ended_at IS NULL AND g.revoked_at IS NULL AND g.valid_from <= statement_timestamp()
              AND (g.valid_until IS NULL OR g.valid_until > statement_timestamp()))
    $$
"""
# Holding the motion makes two decisions that name it wait for each other, so the second one finds the first.
USE_MOTION = """
    CREATE FUNCTION finance_use_motion(motion uuid, committee uuid, used_by uuid) RETURNS void
    LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
    DECLARE
        decided record;
    BEGIN
        SELECT o.status, o.category, o.workspace_id INTO decided
        FROM workspaces_committeemotion o WHERE o.id = motion FOR NO KEY UPDATE;
        PERFORM finance_refuse_if(
            (decided.status, decided.category, decided.workspace_id)
                IS DISTINCT FROM ('adopted'::text, 'finance'::text, committee),
            'a decision about money rests on a finance motion its committee adopted');
        IF EXISTS (SELECT 1 FROM finance_budget b WHERE b.ratified_motion_id = motion AND b.id <> used_by)
            OR EXISTS (SELECT 1 FROM finance_budgetvirement v WHERE v.ratified_motion_id = motion AND v.id <> used_by)
            OR EXISTS (
                SELECT 1 FROM finance_budgetvarianceoverrideapproval a
                WHERE a.ratified_motion_id = motion AND a.id <> used_by)
        THEN
            RAISE EXCEPTION 'a motion is used for one decision'
                USING ERRCODE = '23505', CONSTRAINT = 'finance_motion_used_once';
        END IF;
    END;
    $$
"""
TODAY = "(statement_timestamp() AT TIME ZONE 'Africa/Nairobi')::date"
SPENDABLE = f"""
    CREATE FUNCTION finance_require_spendable(budget uuid) RETURNS void
    LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
    BEGIN
        PERFORM finance_refuse_if(
            NOT EXISTS (
                SELECT 1 FROM finance_budget b
                WHERE b.id = budget AND b.status = 'ACTIVE' AND {TODAY} BETWEEN b.starts_on AND b.ends_on),
            'money is only committed under an active budget that covers today');
    END;
    $$
"""  # noqa: S608
_STRICTNESS = """array_position(
            ARRAY['UNRESTRICTED', 'BOARD_DESIGNATED', 'DONOR_RESTRICTED_PURPOSE'],
            CASE {0}.restriction_kind WHEN 'DONOR_RESTRICTED_TIME' THEN 'DONOR_RESTRICTED_PURPOSE'
                ELSE {0}.restriction_kind END::text)"""
# Money that changes pools keeps every condition it came in under, or it does not move.
KEEPS_RESTRICTIONS = f"""
    CREATE FUNCTION finance_require_restrictions_kept(source uuid, dest uuid) RETURNS void
    LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
    DECLARE
        given finance_fundpool;
        taken finance_fundpool;
    BEGIN
        SELECT * INTO given FROM finance_fundpool p WHERE p.id = source;
        SELECT * INTO taken FROM finance_fundpool p WHERE p.id = dest;
        PERFORM finance_refuse_if(
            NOT COALESCE(
                given.restriction_kind = 'UNRESTRICTED' OR (
                    {_STRICTNESS.format("taken")} >= {_STRICTNESS.format("given")}
                    AND (cardinality(given.allowed_committee_ids) = 0
                        OR (cardinality(taken.allowed_committee_ids) > 0
                            AND taken.allowed_committee_ids <@ given.allowed_committee_ids))
                    AND (cardinality(given.allowed_categories) = 0
                        OR (cardinality(taken.allowed_categories) > 0
                            AND taken.allowed_categories <@ given.allowed_categories))
                    AND (given.max_admin_overhead_bps IS NULL
                        OR COALESCE(taken.max_admin_overhead_bps <= given.max_admin_overhead_bps, false))
                    AND (given.available_from IS NULL
                        OR COALESCE(taken.available_from >= given.available_from, false))
                    AND (given.restriction_expires_on IS NULL
                        OR COALESCE(taken.restriction_expires_on <= given.restriction_expires_on, false))),
                false),
            'restricted money never moves into a pool with looser conditions');
    END;
    $$
"""  # noqa: S608
# An unknown committee or kind of cost never meets a condition that names some.
ALLOWS_PURPOSE = """
    CREATE FUNCTION finance_require_purpose(source uuid, committee uuid, category text, spent_on date) RETURNS void
    LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
    DECLARE
        pool finance_fundpool;
    BEGIN
        SELECT * INTO STRICT pool FROM finance_fundpool p WHERE p.id = source;
        PERFORM finance_refuse_if(
            cardinality(pool.allowed_committee_ids) > 0
            AND (committee = ANY (pool.allowed_committee_ids)) IS NOT TRUE,
            'this money is restricted to other committees');
        PERFORM finance_refuse_if(
            cardinality(pool.allowed_categories) > 0 AND (category = ANY (pool.allowed_categories)) IS NOT TRUE,
            'this money is restricted to other kinds of cost');
        PERFORM finance_refuse_if(
            COALESCE(pool.available_from > spent_on, false) OR COALESCE(pool.restriction_expires_on < spent_on, false),
            'this money is restricted to another time');
    END;
    $$
"""
# Money exchanged into another pool takes its share of the limit along, or each pool it passes would allow that again.
WITHIN_OVERHEAD = f"""
    CREATE FUNCTION finance_require_overhead(source uuid, adding bigint, leaving bigint) RETURNS void
    LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
    DECLARE
        most integer;
        overhead numeric;
        received numeric;
    BEGIN
        SELECT p.max_admin_overhead_bps INTO STRICT most FROM finance_fundpool p WHERE p.id = source;
        IF most IS NULL THEN
            RETURN;
        END IF;
        SELECT COALESCE(sum(e.remaining_minor + e.disbursed_minor), 0) INTO overhead
        FROM finance_budgetencumbrance e JOIN finance_budgetline l ON l.id = e.budget_line_id
        WHERE e.fund_pool_id = source AND l.is_admin_overhead;
        SELECT overhead + COALESCE(sum(w.amount_minor), 0) INTO overhead
        FROM finance_fundpoolwithdrawal w WHERE w.fund_pool_id = source AND w.status = 'EXECUTED';
        SELECT COALESCE(sum(m.delta_minor), 0) INTO received
        FROM finance_fundmovement m
        WHERE m.fund_pool_id = source AND (m.delta_minor > 0 OR m.kind = 'FX_TRANSFER_OUT');
        PERFORM finance_refuse_if(
            (overhead + adding)::numeric * {BPS} > (received - leaving)::numeric * most,
            'this passes the share of the money that may go to overhead');
    END;
    $$
"""  # noqa: S608
HELPERS = {
    "finance_holds_office(uuid, uuid, text[])": HOLDS_OFFICE,
    "finance_use_motion(uuid, uuid, uuid)": USE_MOTION,
    "finance_require_spendable(uuid)": SPENDABLE,
    "finance_require_restrictions_kept(uuid, uuid)": KEEPS_RESTRICTIONS,
    "finance_require_purpose(uuid, uuid, text, date)": ALLOWS_PURPOSE,
    "finance_require_overhead(uuid, bigint, bigint)": WITHIN_OVERHEAD,
}

COUNTS_A_VERSION = "PERFORM finance_refuse_if(NEW.version <> OLD.version + 1, 'each change counts one version');"
STARTS_AT_ONE = "PERFORM finance_refuse_if(NEW.version <> 1, 'a record starts at its first version');"

GUARD_BUDGET = f"""
    IF TG_OP = 'INSERT' THEN
        {STARTS_AT_ONE}
        PERFORM finance_refuse_if(NEW.status <> 'DRAFT', 'a budget starts as a draft');
        PERFORM finance_refuse_if(
            NEW.prepared_by_id IS DISTINCT FROM app_actor_id()
            OR NOT finance_holds_office(NEW.workspace_id, NEW.prepared_by_id, ARRAY['treasurer']),
            'a committee''s treasurer prepares its budget');
    ELSE
        {COUNTS_A_VERSION}
        PERFORM finance_refuse_if(
            NEW.status <> OLD.status AND (OLD.status, NEW.status) NOT IN (
                ('DRAFT', 'PENDING_RATIFICATION'), ('PENDING_RATIFICATION', 'DRAFT'),
                ('PENDING_RATIFICATION', 'ACTIVE'), ('ACTIVE', 'FROZEN'), ('FROZEN', 'ACTIVE'),
                ('ACTIVE', 'CLOSED'), ('FROZEN', 'CLOSED')),
            'a budget is drafted, then sent, then ratified');
        PERFORM finance_refuse_if(
            (OLD.status <> 'DRAFT' OR NEW.status <> 'DRAFT')
            AND (NEW.title, NEW.starts_on, NEW.ends_on, NEW.minor_virement_max_minor, NEW.parent_id, NEW.subject_id)
                IS DISTINCT FROM (OLD.title, OLD.starts_on, OLD.ends_on, OLD.minor_virement_max_minor, OLD.parent_id,
                    OLD.subject_id),
            'only a draft budget changes');
        PERFORM finance_refuse_if(
            NEW.status <> 'DRAFT' AND OLD.status <> 'DRAFT'
            AND (NEW.submitted_by_id, NEW.submitted_at) IS DISTINCT FROM (OLD.submitted_by_id, OLD.submitted_at),
            'who sent a budget stays on record');
        PERFORM finance_refuse_if(
            OLD.ratified_at IS NOT NULL
            AND (NEW.ratified_by_id, NEW.ratified_at, NEW.ratified_motion_id)
                IS DISTINCT FROM (OLD.ratified_by_id, OLD.ratified_at, OLD.ratified_motion_id),
            'a ratified budget keeps the decision that made it so');
        IF OLD.status = 'DRAFT' AND NEW.status = 'PENDING_RATIFICATION' THEN
            PERFORM finance_refuse_if(
                NEW.submitted_by_id IS DISTINCT FROM app_actor_id()
                OR NOT finance_holds_office(NEW.workspace_id, NEW.submitted_by_id, ARRAY['treasurer']),
                'a committee''s treasurer sends its budget');
            PERFORM finance_refuse_if(
                NOT EXISTS (SELECT 1 FROM finance_budgetline l WHERE l.budget_id = NEW.id), 'a budget has lines');
        ELSIF OLD.status = 'PENDING_RATIFICATION' AND NEW.status = 'ACTIVE' THEN
            PERFORM finance_refuse_if(
                NEW.ratified_by_id IS DISTINCT FROM app_actor_id()
                OR NOT finance_holds_office(NEW.workspace_id, NEW.ratified_by_id, ARRAY['chair', 'approver']),
                'a chair or an approver of the committee ratifies its budget');
            PERFORM finance_use_motion(NEW.ratified_motion_id, NEW.workspace_id, NEW.id);
        END IF;
    END IF;
    IF NEW.parent_id IS NOT NULL AND (TG_OP = 'INSERT' OR NEW.parent_id IS DISTINCT FROM OLD.parent_id) THEN
        SELECT b.hierarchy_level, b.currency INTO above FROM finance_budget b WHERE b.id = NEW.parent_id;
        PERFORM finance_refuse_if(
            above.currency IS DISTINCT FROM NEW.currency
            OR array_position(levels, above.hierarchy_level::text) >= array_position(levels, NEW.hierarchy_level::text)
            OR (above.hierarchy_level, NEW.hierarchy_level) = ('EVENT', 'SCHOOL'),
            'a budget belongs under one of a higher level in the same currency');
    END IF;
"""  # noqa: S608
LEVELS = "ARRAY['ORGANIZATION_MASTER', 'COMMITTEE', 'PROGRAMME_CYCLE', 'EVENT', 'SCHOOL']"

GUARD_LINE = f"""
    IF TG_OP = 'UPDATE' THEN
        {COUNTS_A_VERSION}
    ELSE
        SELECT b.status INTO state FROM finance_budget b
        WHERE b.id = CASE TG_OP WHEN 'DELETE' THEN OLD.budget_id ELSE NEW.budget_id END FOR SHARE;
        PERFORM finance_refuse_if(state IS DISTINCT FROM 'DRAFT', 'only a draft budget gains or loses lines');
        IF TG_OP = 'DELETE' THEN
            PERFORM set_config('app.is_system', caller_system, true);
            RETURN OLD;
        END IF;
        {STARTS_AT_ONE}
        PERFORM finance_refuse_if(
            (NEW.approved_minor, NEW.variance_override_minor, NEW.encumbered_minor, NEW.disbursed_minor,
             NEW.cumulative_virement_out_minor)
                IS DISTINCT FROM (NEW.original_approved_minor, 0::bigint, 0::bigint, 0::bigint, 0::bigint),
            'a line starts unused');
    END IF;
"""  # noqa: S608

_LINES_BUDGET = """
    SELECT b.workspace_id, b.id INTO owner
    FROM finance_budgetline l JOIN finance_budget b ON b.id = l.budget_id WHERE l.id = NEW.budget_line_id;
"""
GUARD_OVERRIDE = f"""
    {_LINES_BUDGET}
    IF TG_OP = 'INSERT' THEN
        {STARTS_AT_ONE}
        PERFORM finance_refuse_if(
            NEW.status <> 'REQUESTED' OR NEW.requested_by_id IS DISTINCT FROM app_actor_id()
            OR NOT finance_holds_office(owner.workspace_id, NEW.requested_by_id, ARRAY['treasurer']),
            'a committee''s treasurer asks to pass a ceiling');
    ELSE
        {COUNTS_A_VERSION}
        PERFORM finance_refuse_if(OLD.status <> 'REQUESTED', 'an approved override never changes');
        PERFORM finance_refuse_if(
            NEW.status <> 'APPROVED' OR NEW.approved_by_id IS DISTINCT FROM app_actor_id()
            OR NOT finance_holds_office(owner.workspace_id, NEW.approved_by_id, ARRAY['chair', 'approver']),
            'a chair or an approver of the committee lets a line pass its ceiling');
        PERFORM finance_require_spendable(owner.id);
        IF NEW.ratified_motion_id IS NOT NULL THEN
            PERFORM finance_use_motion(NEW.ratified_motion_id, owner.workspace_id, NEW.id);
        END IF;
    END IF;
"""

# A move is only counted as small together with every earlier move out of the same line.
GUARD_VIREMENT = f"""
    SELECT s.original_approved_minor AS original, s.currency, b.id AS budget, b.workspace_id AS workspace,
           b.minor_virement_max_minor AS small INTO source
    FROM finance_budgetline s JOIN finance_budget b ON b.id = s.budget_id WHERE s.id = NEW.source_line_id;
    SELECT t.currency, b.id AS budget, b.workspace_id AS workspace INTO target
    FROM finance_budgetline t JOIN finance_budget b ON b.id = t.budget_id WHERE t.id = NEW.target_line_id;
    IF TG_OP = 'INSERT' THEN
        {STARTS_AT_ONE}
        PERFORM finance_refuse_if(
            NEW.status <> 'PROPOSED' OR NEW.proposed_by_id IS DISTINCT FROM app_actor_id()
            OR NOT finance_holds_office(source.workspace, NEW.proposed_by_id, ARRAY['treasurer']),
            'the treasurer of the committee that gives the money up proposes a move');
        PERFORM finance_refuse_if(
            (NEW.source_workspace_id, NEW.target_workspace_id, source.currency)
                IS DISTINCT FROM (source.workspace, target.workspace, target.currency),
            'a move names the committees of its two lines, in one currency');
    ELSE
        {COUNTS_A_VERSION}
        PERFORM finance_refuse_if(OLD.status = 'EXECUTED', 'a move that was carried out never changes');
        PERFORM finance_refuse_if(
            NEW.tier <> OLD.tier AND (OLD.tier, NEW.tier) <> ('INTRA_MINOR', 'INTRA_MAJOR'),
            'a move only ever needs more agreement');
        PERFORM finance_refuse_if(
            (OLD.status, NEW.status, NEW.tier = 'CROSS_COMMITTEE') NOT IN (
                ('PROPOSED', 'EXECUTED', false), ('PROPOSED', 'SOURCE_APPROVED', true),
                ('SOURCE_APPROVED', 'EXECUTED', true)),
            'a move is proposed, then agreed to, then carried out');
        IF OLD.status = 'PROPOSED' THEN
            PERFORM finance_refuse_if(
                NEW.approved_by_id IS DISTINCT FROM app_actor_id()
                OR NOT finance_holds_office(source.workspace, NEW.approved_by_id, ARRAY['chair']),
                'the chair of the committee that gives the money up agrees to the move');
            IF NEW.tier <> 'INTRA_MINOR' THEN
                PERFORM finance_use_motion(NEW.ratified_motion_id, source.workspace, NEW.id);
            END IF;
        ELSE
            PERFORM finance_refuse_if(
                (NEW.approved_by_id, NEW.approved_at, NEW.ratified_motion_id)
                    IS DISTINCT FROM (OLD.approved_by_id, OLD.approved_at, OLD.ratified_motion_id),
                'an agreement stays as it was given');
        END IF;
        IF NEW.status = 'EXECUTED' THEN
            PERFORM finance_require_spendable(source.budget);
            PERFORM finance_require_spendable(target.budget);
        END IF;
        IF NEW.tier = 'INTRA_MINOR' THEN
            SELECT COALESCE(sum(v.amount_minor), 0) INTO moved FROM finance_budgetvirement v
            WHERE v.source_line_id = NEW.source_line_id AND v.status = 'EXECUTED' AND v.id <> NEW.id;
            PERFORM finance_refuse_if(
                NEW.ratified_motion_id IS NOT NULL OR NEW.amount_minor > source.small
                OR (moved + NEW.amount_minor)::numeric * {BPS} > source.original::numeric * {MAX_MINOR_VIREMENT_BPS},
                'a larger move needs a motion');
        ELSIF NEW.status = 'EXECUTED' AND NEW.tier = 'CROSS_COMMITTEE' THEN
            PERFORM finance_refuse_if(
                NEW.accepted_by_id IS DISTINCT FROM app_actor_id()
                OR NOT finance_holds_office(target.workspace, NEW.accepted_by_id, ARRAY['chair']),
                'the chair of the committee that receives the money accepts it');
            PERFORM finance_refuse_if(
                NOT EXISTS (
                    SELECT 1 FROM workspaces_crosscommitteelink k
                    WHERE k.id = NEW.collaboration_link_id AND k.status = 'active'
                      AND k.expires_at > statement_timestamp()
                      AND ((k.source_committee_id, k.target_committee_id) = (source.workspace, target.workspace)
                           OR (k.source_committee_id, k.target_committee_id) = (target.workspace, source.workspace))
                      AND (k.link_type = 'joint_channel'
                           OR (k.resource_type = 'finance_budget'
                               AND k.resource_id IN (source.budget, target.budget)))),
                'two committees move money while they work together');
        END IF;
    END IF;
"""  # noqa: S608

GUARD_ENCUMBRANCE = f"""
    IF TG_OP = 'INSERT' THEN
        {STARTS_AT_ONE}
        PERFORM finance_refuse_if(
            NEW.created_by_id IS DISTINCT FROM app_actor_id(), 'a record names the person who made it');
        PERFORM finance_refuse_if(
            (NEW.remaining_minor, NEW.disbursed_minor, NEW.released_minor)
                IS DISTINCT FROM (NEW.original_minor, 0::bigint, 0::bigint),
            'an encumbrance starts whole');
        SELECT l.budget_id INTO budget FROM finance_budgetline l WHERE l.id = NEW.budget_line_id;
        PERFORM finance_require_spendable(budget);
    ELSE
        {COUNTS_A_VERSION}
        PERFORM finance_refuse_if(
            NEW.disbursed_minor < OLD.disbursed_minor OR NEW.released_minor < OLD.released_minor,
            'what was paid or released stays so');
    END IF;
"""  # noqa: S608
GUARD_STEP = """
    PERFORM finance_refuse_if(
        NEW.recorded_by_id IS DISTINCT FROM app_actor_id(), 'a record names the person who made it');
"""
GUARD_POOL_RESERVE = """
    PERFORM finance_refuse_if(NEW.encumbered_minor <> 0, 'a pool starts with nothing promised');
    PERFORM finance_refuse_if(
        NOT EXISTS (
            SELECT 1 FROM finance_chartofaccount c
            WHERE c.id = NEW.asset_account_id AND c.account_type = 'ASSET' AND c.is_posting_allowed
              AND c.currency_lock = NEW.currency),
        'a pool is kept in an asset account of its own currency');
"""
GUARD_EVENT_LINE = """
    IF NEW.governance_line_id IS NOT NULL
        AND (TG_OP = 'INSERT' OR NEW.governance_line_id IS DISTINCT FROM OLD.governance_line_id) THEN
        PERFORM finance_refuse_if(
            NOT EXISTS (
                SELECT 1 FROM finance_budgetline l JOIN finance_budget b ON b.id = l.budget_id
                JOIN workspaces_committeeworkspace w ON w.id = b.workspace_id
                WHERE l.id = NEW.governance_line_id AND b.status = 'ACTIVE' AND b.hierarchy_level = 'EVENT'
                  AND b.subject_id = NEW.event_id AND NOT w.is_safeguarding_compartment),
            'an event line counts against an active budget of its own event');
    END IF;
    IF TG_OP = 'UPDATE' AND NEW.category <> OLD.category THEN
        PERFORM finance_refuse_if(
            EXISTS (
                SELECT 1 FROM finance_missionallocation a
                JOIN finance_fundmovement m ON m.allocation_id = a.id
                JOIN finance_fundpool p ON p.id = m.fund_pool_id
                WHERE a.budget_line_id = NEW.id AND cardinality(p.allowed_categories) > 0
                  AND NEW.category <> ALL (p.allowed_categories)),
            'what restricted money paid for stays a kind of cost it allows');
    END IF;
"""
# The pool is held, so two uses of it cannot both count themselves within its limit on overhead.
GUARD_RESTRICTION = f"""
    SELECT b.workspace_id, l.category, l.is_admin_overhead INTO spending
    FROM finance_budgetline l JOIN finance_budget b ON b.id = l.budget_id WHERE l.id = NEW.budget_line_id;
    SELECT * INTO pool FROM finance_fundpool p WHERE p.id = NEW.fund_pool_id FOR NO KEY UPDATE;
    PERFORM finance_refuse_if(pool.archived_at IS NOT NULL, 'an archived pool pays nothing');
    PERFORM finance_require_purpose(pool.id, spending.workspace_id, spending.category, {TODAY});
    IF spending.is_admin_overhead THEN
        PERFORM finance_require_overhead(pool.id, NEW.original_minor, 0);
    END IF;
"""  # noqa: S608

# An entry made from a pool's payment is about the committee and what the payment was for. The event's own line says
# what was bought and the committee's line what it counts as, and a donor's condition holds for both.
# The leg that names no pool is left to the ledger, which refuses any entry made from it.
GUARD_LEDGER_SPENDING = """
    SELECT m.fund_pool_id AS pool, (m.recorded_at AT TIME ZONE 'Africa/Nairobi')::date AS spent_on,
           COALESCE(u.workspace_id, b.committee_id) AS committee,
           g.category AS counted_as, COALESCE(e.category, g.category) AS category
    INTO spending
    FROM finance_journalbatch b
    JOIN finance_fundmovement m
        ON m.id = b.source_movement_id AND m.fx_transfer_id IS NULL AND m.fund_pool_id IS NOT NULL
    JOIN finance_chartofaccount c ON c.id = NEW.account_id AND c.code LIKE '5%'
    LEFT JOIN finance_missionallocation a ON a.id = m.allocation_id
    LEFT JOIN finance_eventbudgetline e ON e.id = a.budget_line_id
    LEFT JOIN finance_budgetline g ON g.id = e.governance_line_id
    LEFT JOIN finance_budget u ON u.id = g.budget_id
    WHERE b.id = NEW.batch_id AND NEW.debit_minor > 0;
    IF FOUND THEN
        PERFORM finance_require_purpose(spending.pool, spending.committee, spending.category, spending.spent_on);
        IF spending.counted_as IS NOT NULL THEN
            PERFORM finance_require_purpose(
                spending.pool, spending.committee, spending.counted_as, spending.spent_on);
        END IF;
    END IF;
"""
# A withdrawal names no line, so all of it counts towards the limit on running costs.
GUARD_WITHDRAWAL = """
    IF NEW.status = 'EXECUTED' AND OLD.status <> 'EXECUTED' THEN
        PERFORM 1 FROM finance_fundpool p WHERE p.id = NEW.fund_pool_id FOR NO KEY UPDATE;
        PERFORM finance_require_overhead(NEW.fund_pool_id, NEW.amount_minor, 0);
    END IF;
"""
# Cancelling moves nothing, so it stays possible whatever became of the pools.
GUARD_EXCHANGE = """
    IF NEW.status <> 'CANCELLED' THEN
        PERFORM finance_require_restrictions_kept(NEW.source_pool_id, NEW.dest_pool_id);
        PERFORM finance_require_overhead(
            NEW.source_pool_id, 0,
            CASE WHEN EXISTS (
                SELECT 1 FROM finance_fundmovement m WHERE m.fx_transfer_id = NEW.id AND m.kind = 'FX_TRANSFER_OUT')
            THEN 0 ELSE NEW.source_debited_minor END);
    END IF;
"""

# (table, trigger and function, events, variables, body). Triggers on one table fire in order of name.
GUARDS = [
    (BUDGET, "finance_guard_budget", "INSERT OR UPDATE", f"above record; levels text[] := {LEVELS};", GUARD_BUDGET),
    (LINE, "finance_guard_budget_line", "INSERT OR UPDATE OR DELETE", "state text;", GUARD_LINE),
    (OVERRIDE, "finance_guard_override", "INSERT OR UPDATE", "owner record;", GUARD_OVERRIDE),
    (
        VIREMENT,
        "finance_guard_virement_execution",
        "INSERT OR UPDATE",
        "source record; target record; moved numeric;",
        GUARD_VIREMENT,
    ),
    (ENCUMBRANCE, "finance_guard_encumbrance", "INSERT OR UPDATE", "budget uuid;", GUARD_ENCUMBRANCE),
    (
        ENCUMBRANCE,
        "finance_guard_restricted_pool_purpose",
        "INSERT",
        "spending record; pool record;",
        GUARD_RESTRICTION,
    ),
    (STEP, "finance_guard_encumbrance_event", "INSERT", "", GUARD_STEP),
    (JOURNAL_LINE, "finance_guard_restricted_spending", "INSERT", "spending record;", GUARD_LEDGER_SPENDING),
    (WITHDRAWAL, "finance_guard_withdrawal_overhead", "UPDATE OF status", "", GUARD_WITHDRAWAL),
    (EXCHANGE, "finance_guard_restricted_exchange", "INSERT OR UPDATE", "", GUARD_EXCHANGE),
    (POOL, "finance_guard_pool_reserve", "INSERT", "", GUARD_POOL_RESERVE),
    (
        EVENT_LINE,
        "finance_guard_event_line_ceiling",
        "INSERT OR UPDATE OF governance_line_id, category",
        "",
        GUARD_EVENT_LINE,
    ),
]

RECONCILE_ENCUMBRANCES = """
    CASE TG_TABLE_NAME
        WHEN 'finance_fundpool' THEN pool := NEW.id;
        WHEN 'finance_budgetline' THEN line := NEW.id;
        WHEN 'finance_budgetencumbrance' THEN line := NEW.budget_line_id; pool := NEW.fund_pool_id; held := NEW.id;
        ELSE held := NEW.encumbrance_id;
    END CASE;
    broken := EXISTS (
            SELECT 1 FROM finance_budgetline l,
            LATERAL (
                SELECT COALESCE(sum(e.remaining_minor), 0) AS remaining FROM finance_budgetencumbrance e
                WHERE e.budget_line_id = l.id AND e.remaining_minor > 0) active,
            LATERAL (
                SELECT COALESCE(sum(e.disbursed_minor), 0) AS disbursed FROM finance_budgetencumbrance e
                WHERE e.budget_line_id = l.id) settled
            WHERE l.id = line AND (l.encumbered_minor, l.disbursed_minor)
                IS DISTINCT FROM (active.remaining, settled.disbursed))
        OR EXISTS (
            SELECT 1 FROM finance_fundpool p WHERE p.id = pool AND p.encumbered_minor IS DISTINCT FROM (
                SELECT COALESCE(sum(e.remaining_minor), 0) FROM finance_budgetencumbrance e
                WHERE e.fund_pool_id = p.id AND e.remaining_minor > 0))
        OR EXISTS (
            SELECT 1 FROM finance_budgetencumbrance e,
            LATERAL (
                SELECT COALESCE(sum(s.amount_minor) FILTER (WHERE s.kind = 'RESERVED'), 0) AS reserved,
                       COALESCE(sum(s.amount_minor) FILTER (WHERE s.kind = 'RELEASED'), 0) AS released,
                       COALESCE(sum(s.amount_minor) FILTER (WHERE s.kind = 'DISBURSED'), 0) AS disbursed
                FROM finance_encumbranceevent s WHERE s.encumbrance_id = e.id) steps
            WHERE e.id = held AND (e.original_minor, e.released_minor, e.disbursed_minor)
                IS DISTINCT FROM (steps.reserved, steps.released, steps.disbursed));
    IF broken THEN
        RAISE EXCEPTION 'what a line and a pool have promised is what their encumbrances add up to'
            USING ERRCODE = '23514', CONSTRAINT = 'finance_encumbrance_totals_reconcile';
    END IF;
"""
RECONCILE_CEILING = """
    CASE TG_TABLE_NAME
        WHEN 'finance_budgetline' THEN lines := ARRAY[NEW.id];
        WHEN 'finance_budgetvirement' THEN lines := ARRAY[NEW.source_line_id, NEW.target_line_id];
        ELSE lines := ARRAY[NEW.budget_line_id];
    END CASE;
    IF EXISTS (
        SELECT 1 FROM finance_budgetline l,
        LATERAL (
            SELECT COALESCE(sum(v.amount_minor) FILTER (WHERE v.source_line_id = l.id), 0) AS gave,
                   COALESCE(sum(v.amount_minor) FILTER (WHERE v.target_line_id = l.id), 0) AS received
            FROM finance_budgetvirement v
            WHERE v.status = 'EXECUTED' AND l.id IN (v.source_line_id, v.target_line_id)) moved,
        LATERAL (
            SELECT COALESCE(sum(a.amount_minor), 0) AS extra FROM finance_budgetvarianceoverrideapproval a
            WHERE a.budget_line_id = l.id AND a.status = 'APPROVED') allowed
        WHERE l.id = ANY (lines) AND (l.approved_minor, l.cumulative_virement_out_minor, l.variance_override_minor)
            IS DISTINCT FROM (l.original_approved_minor - moved.gave + moved.received, moved.gave, allowed.extra)
    ) THEN
        RAISE EXCEPTION 'a ceiling is what was approved, moved and allowed on top'
            USING ERRCODE = '23514', CONSTRAINT = 'finance_line_ceiling_reconciles';
    END IF;
"""
# (function, variables, body)
RECONCILERS = [
    (
        "finance_reconcile_encumbrance_totals",
        "line uuid; pool uuid; held uuid; broken boolean;",
        RECONCILE_ENCUMBRANCES,
    ),
    ("finance_reconcile_line_ceiling", "lines uuid[];", RECONCILE_CEILING),
]
# (trigger, table, events, function); each runs once the whole change is in place.
AT_COMMIT = [
    (
        "finance_pool_promises_reconcile",
        POOL,
        "INSERT OR UPDATE OF encumbered_minor",
        "finance_reconcile_encumbrance_totals",
    ),
    (
        "finance_line_promises_reconcile",
        LINE,
        "INSERT OR UPDATE OF encumbered_minor, disbursed_minor",
        "finance_reconcile_encumbrance_totals",
    ),
    ("finance_encumbrance_reconciles", ENCUMBRANCE, "INSERT OR UPDATE", "finance_reconcile_encumbrance_totals"),
    ("finance_encumbrance_event_reconciles", STEP, "INSERT", "finance_reconcile_encumbrance_totals"),
    (
        "finance_line_ceiling_reconciles",
        LINE,
        "INSERT OR UPDATE OF approved_minor, cumulative_virement_out_minor, variance_override_minor",
        "finance_reconcile_line_ceiling",
    ),
    ("finance_virement_reconciles", VIREMENT, "UPDATE OF status", "finance_reconcile_line_ceiling"),
    ("finance_override_reconciles", OVERRIDE, "UPDATE OF status", "finance_reconcile_line_ceiling"),
]
# A draft's lines are the only rows that are ever taken away.
KEPT = tuple(table for table in TABLES if table not in {LINE, STEP})
APPEND_ONLY = append_only_sql(STEP)

FORWARD_SQL = [
    OWNS_WITH_BUDGETS,
    *HELPERS.values(),
    *(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC" for signature in HELPERS),
    *(
        f"ALTER TABLE {table} ADD CONSTRAINT {name} FOREIGN KEY ({columns}) REFERENCES {target} ({target_columns}) "
        "DEFERRABLE INITIALLY DEFERRED"
        for table, name, columns, target, target_columns in COMPOSITE_KEYS
    ),
    *(f"ALTER TABLE {table} ADD CONSTRAINT {name} CHECK ({condition})" for table, name, condition in CHECKS),
    *(
        f"CREATE INDEX {name} ON {on} INCLUDE (remaining_minor) WHERE remaining_minor > 0"
        for name, on in INDEXES.items()
    ),
    *(f"ALTER TABLE {table} SET ({', '.join(settings)})" for table, settings in STORAGE.items()),
    *(
        statement
        for name, variables, body in (*((name, *rest) for _, name, _, *rest in GUARDS), *RECONCILERS)
        for statement in guard_sql(name, variables, body)
    ),
    *(
        f"CREATE TRIGGER {name} BEFORE {events} ON {table} FOR EACH ROW EXECUTE FUNCTION {name}()"
        for table, name, events, _, _ in GUARDS
    ),
    *(
        f"CREATE CONSTRAINT TRIGGER {trigger} AFTER {events} ON {table} DEFERRABLE INITIALLY DEFERRED "
        f"FOR EACH ROW EXECUTE FUNCTION {function}()"
        for trigger, table, events, function in AT_COMMIT
    ),
    *(
        f"CREATE TRIGGER {table}_no_delete BEFORE DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION app_refuse_change()"
        for table in KEPT
    ),
    *(statement for forward, _ in (*FIXED, APPEND_ONLY, *SECURED) for statement in forward),
]
REVERSE_SQL = [
    *(statement for _, reverse in (*SECURED, APPEND_ONLY, *FIXED) for statement in reverse),
    *(f"DROP TRIGGER IF EXISTS {table}_no_delete ON {table}" for table in KEPT),
    *(f"DROP TRIGGER IF EXISTS {trigger} ON {table}" for trigger, table, _, _ in AT_COMMIT),
    *(f"DROP TRIGGER IF EXISTS {name} ON {table}" for table, name, _, _, _ in GUARDS),
    *(f"DROP FUNCTION IF EXISTS {name}()" for name, _, _ in RECONCILERS),
    *(f"DROP FUNCTION IF EXISTS {name}()" for _, name, _, _, _ in GUARDS),
    *(
        f"ALTER TABLE {table} RESET ({', '.join(one.partition(' ')[0] for one in settings)})"
        for table, settings in STORAGE.items()
    ),
    *(f"DROP INDEX IF EXISTS {name}" for name in INDEXES),
    *(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {name}" for table, name, _ in CHECKS),
    *(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {name}" for table, name, *_ in reversed(COMPOSITE_KEYS)),
    *(f"DROP FUNCTION IF EXISTS {signature}" for signature in HELPERS),
    OWNS_WITHOUT_BUDGETS,
]

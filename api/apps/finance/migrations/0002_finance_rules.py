"""What finance records allow and who may see or change them, enforced by the database.

Row-level security decides who. Writes run as the person making them, so the policies below carry the policy
actions' roles. Guard triggers decide what: they hold for the server's own work too, and read with system
rights, so a row the person may not see still counts. They switch app.is_system themselves, because these
tables force row-level security on their owner as well, and they put pg_temp last in the search path, so a
temporary table can never stand in for a real one. A trigger fires whoever may call its function, so nobody may.

Money is checked again at commit: a pool's balance is what its movements add up to, and a payment has both of
its legs, whatever wrote them.
"""

from string import Template

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from apps.platform.db.append_only import append_only_sql
from apps.platform.db.row_policies import IS_ACTOR, Policy, covers_scope, fixed_columns, role_array, secure_table

POOL = "finance_fundpool"
WITHDRAWAL = "finance_fundpoolwithdrawal"
LINE = "finance_eventbudgetline"
RECORD = "finance_financialrecord"
ALLOCATION = "finance_missionallocation"
MOVEMENT = "finance_fundmovement"
SCOPE = "identity_scopenode"
TABLES = (POOL, WITHDRAWAL, LINE, RECORD, ALLOCATION, MOVEMENT)

# Fixed copies of the policy's role sets, so this migration never changes meaning; a test compares them.
FINANCE_VIEW = (
    "System Admin",
    "Leadership coordinator",
    "Event coordinator",
    "Mission coordinator",
    "Retreat coordinator",
)
POOL_VIEW = ("System Admin", "Leadership coordinator")
POOL_MANAGE = ("System Admin", "Leadership coordinator")
WITHDRAW_REQUEST = ("System Admin", "Leadership coordinator")
WITHDRAW_DECIDE = ("System Admin", "Leadership coordinator")
BUDGET_EDIT = ("Event coordinator", "Mission coordinator", "System Admin")
BUDGET_DELETE = ("System Admin",)
ALLOCATION_EDIT = ("System Admin", "Mission coordinator")
ALLOCATION_DISBURSE = ("System Admin", "Leadership coordinator")
# Everyone with one of the steps on an allocation; the guard decides which step a change is.
ALLOCATION_CHANGE = ("Leadership coordinator", "Mission coordinator", "System Admin")
ALLOCATION_DELETE = ("System Admin",)


def _org(roles: tuple[str, ...]) -> str:
    return f"(SELECT app_has_org_grant({role_array(roles)}))"


def _event(roles: tuple[str, ...]) -> str:
    return covers_scope("EVENT", "event_id", roles)


POLICIES = {
    POOL: [
        Policy("read", "SELECT", _org(POOL_VIEW)),
        Policy("add", "INSERT", check=f"{_org(POOL_MANAGE)} AND created_by_id = {IS_ACTOR}"),
        Policy("change", "UPDATE", _org(POOL_MANAGE), _org(POOL_MANAGE)),
    ],
    WITHDRAWAL: [
        Policy("read", "SELECT", _org(POOL_VIEW)),
        Policy("add", "INSERT", check=f"{_org(WITHDRAW_REQUEST)} AND requested_by_id = {IS_ACTOR}"),
        Policy("change", "UPDATE", _org(WITHDRAW_DECIDE), _org(WITHDRAW_DECIDE)),
    ],
    LINE: [
        Policy("read", "SELECT", _event(FINANCE_VIEW)),
        Policy("add", "INSERT", check=f"{_event(BUDGET_EDIT)} AND created_by_id = {IS_ACTOR}"),
        Policy("change", "UPDATE", _event(BUDGET_EDIT), _event(BUDGET_EDIT)),
        Policy("remove", "DELETE", _event(BUDGET_DELETE)),
    ],
    RECORD: [
        Policy("read", "SELECT", _event(FINANCE_VIEW)),
        Policy("add", "INSERT", check=f"{_event(BUDGET_EDIT)} AND created_by_id = {IS_ACTOR}"),
        Policy("change", "UPDATE", _event(BUDGET_EDIT), _event(BUDGET_EDIT)),
    ],
    ALLOCATION: [
        Policy("read", "SELECT", _event(FINANCE_VIEW)),
        Policy("add", "INSERT", check=f"{_event(ALLOCATION_EDIT)} AND created_by_id = {IS_ACTOR}"),
        Policy("change", "UPDATE", _event(ALLOCATION_CHANGE), _event(ALLOCATION_CHANGE)),
        Policy("remove", "DELETE", _event(ALLOCATION_DELETE)),
    ],
    # A pool's leg names no event and an event's leg names no pool, so neither audience learns the other half.
    MOVEMENT: [
        Policy("pool_read", "SELECT", f"fund_pool_id IS NOT NULL AND event_id IS NULL AND {_org(POOL_VIEW)}"),
        Policy(
            "pool_add",
            "INSERT",
            check=f"fund_pool_id IS NOT NULL AND event_id IS NULL AND recorded_by_id = {IS_ACTOR} "
            f"AND {_org(POOL_MANAGE)}",
        ),
        Policy("event_read", "SELECT", f"event_id IS NOT NULL AND fund_pool_id IS NULL AND {_event(FINANCE_VIEW)}"),
        Policy(
            "event_add",
            "INSERT",
            check=f"event_id IS NOT NULL AND fund_pool_id IS NULL AND recorded_by_id = {IS_ACTOR} "
            f"AND {_event(ALLOCATION_DISBURSE)}",
        ),
    ],
}

# (table, constraint, columns, target table, target columns)
COMPOSITE_KEYS = [
    (WITHDRAWAL, "in_the_pools_currency", "fund_pool_id, currency", POOL, "id, currency"),
    (LINE, "on_an_event", "event_id, event_scope_kind", SCOPE, "id, kind"),
    (RECORD, "on_an_event", "event_id, event_scope_kind", SCOPE, "id, kind"),
    (RECORD, "on_its_events_line", "budget_line_id, event_id, currency", LINE, "id, event_id, currency"),
    (ALLOCATION, "on_an_event", "event_id, event_scope_kind", SCOPE, "id, kind"),
    (ALLOCATION, "on_its_events_line", "budget_line_id, event_id, currency", LINE, "id, event_id, currency"),
    (MOVEMENT, "in_the_pools_currency", "fund_pool_id, currency", POOL, "id, currency"),
    (MOVEMENT, "on_an_event", "event_id, event_scope_kind", SCOPE, "id, kind"),
    (MOVEMENT, "pays_the_events_allocation", "allocation_id, event_id, currency", ALLOCATION, "id, event_id, currency"),
]

# Checks on the list of drafters, which only the server's database can read inside a condition.
CHECKS = [
    (
        "finance_allocation_drafters_recorded",
        "created_by_id = ANY (drafted_by_ids) AND array_position(drafted_by_ids, NULL) IS NULL",
    ),
    (
        "finance_allocation_approver_never_drafted",
        "approved_by_id IS NULL OR NOT (approved_by_id = ANY (drafted_by_ids))",
    ),
    (
        "finance_allocation_payer_never_drafted",
        "disbursed_by_id IS NULL OR NOT (disbursed_by_id = ANY (drafted_by_ids))",
    ),
]

FIXED = {
    POOL: ("id", "currency", "created_by_id", "created_at"),
    WITHDRAWAL: (
        "id",
        "fund_pool_id",
        "currency",
        "amount_minor",
        "purpose",
        "reference",
        "requested_by_id",
        "created_at",
    ),
    LINE: ("id", "event_id", "event_scope_kind", "currency", "created_by_id", "created_at"),
    RECORD: ("id", "event_id", "event_scope_kind", "created_by_id", "created_at"),
    ALLOCATION: ("id", "event_id", "event_scope_kind", "created_by_id", "created_at"),
}

REFUSE_IF = """
    CREATE FUNCTION finance_refuse_if(refused boolean, message text) RETURNS void
    LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
    BEGIN
        IF refused THEN
            RAISE EXCEPTION '%', message USING ERRCODE = '42501';
        END IF;
    END;
    $$
"""

STARTS = """
        PERFORM finance_refuse_if({person} IS DISTINCT FROM app_actor_id(), 'a record names the person who made it');
        PERFORM finance_refuse_if(NEW.version <> 1, 'a record starts at its first version');
"""
STARTS_ACTIVE = "PERFORM finance_refuse_if(NEW.archived_at IS NOT NULL, 'a record starts active');"
COUNTS_A_VERSION = "PERFORM finance_refuse_if(NEW.version <> OLD.version + 1, 'each change counts one version');"
ARCHIVED_BY_ACTOR = """
        PERFORM finance_refuse_if(
            NEW.archived_by_id IS DISTINCT FROM OLD.archived_by_id AND NEW.archived_by_id IS NOT NULL
            AND NEW.archived_by_id IS DISTINCT FROM app_actor_id(),
            'archiving names the person who did it');
"""
ARCHIVED_STAYS = """
        PERFORM finance_refuse_if(
            OLD.archived_at IS NOT NULL AND NEW.archived_at IS NOT NULL, 'an archived record is restored first');
"""
# Waits for anyone archiving the line, who holds the row until they commit.
LINE_IN_USE = """
    IF NEW.budget_line_id IS NOT NULL AND NEW.archived_at IS NULL THEN
        SELECT l.archived_at INTO line_archived_at FROM finance_eventbudgetline l
        WHERE l.id = NEW.budget_line_id FOR SHARE;
        PERFORM finance_refuse_if(line_archived_at IS NOT NULL, 'an archived budget line takes no charges');
    END IF;
"""

GUARD_POOL = """
    IF TG_OP = 'INSERT' THEN
        $starts_by_creator
        $starts_active
        PERFORM finance_refuse_if(NEW.balance_minor <> 0, 'a pool starts empty');
    ELSE
        $counts_a_version
        $archived_stays
        $archived_by_actor
        PERFORM finance_refuse_if(
            OLD.archived_at IS NULL AND NEW.archived_at IS NOT NULL AND EXISTS (
                SELECT 1 FROM finance_fundpoolwithdrawal w
                WHERE w.fund_pool_id = NEW.id AND w.status IN ('PENDING', 'APPROVED')
            ),
            'a pool with an open withdrawal stays active');
    END IF;
"""

GUARD_WITHDRAWAL = """
    IF TG_OP = 'INSERT' THEN
        $starts_by_requester
        PERFORM finance_refuse_if(NEW.status <> 'PENDING', 'a withdrawal starts undecided');
        SELECT p.archived_at INTO pool_archived_at FROM finance_fundpool p WHERE p.id = NEW.fund_pool_id FOR SHARE;
        PERFORM finance_refuse_if(pool_archived_at IS NOT NULL, 'an archived pool pays nothing');
    ELSE
        PERFORM finance_refuse_if(
            OLD.status IN ('EXECUTED', 'REJECTED', 'CANCELLED'), 'a settled withdrawal never changes');
        $counts_a_version
        PERFORM finance_refuse_if(
            (OLD.status, NEW.status) NOT IN (
                ('PENDING', 'APPROVED'), ('PENDING', 'REJECTED'), ('PENDING', 'CANCELLED'),
                ('APPROVED', 'EXECUTED'), ('APPROVED', 'REJECTED'), ('APPROVED', 'CANCELLED')
            ),
            'a withdrawal is asked for, then approved, then paid');
        PERFORM finance_refuse_if(
            NEW.status IN ('APPROVED', 'REJECTED') AND NEW.approved_by_id IS DISTINCT FROM app_actor_id(),
            'a decision names the person who made it');
        PERFORM finance_refuse_if(
            NEW.status IN ('EXECUTED', 'CANCELLED')
            AND (NEW.approved_by_id, NEW.approved_at, NEW.decision_note)
            IS DISTINCT FROM (OLD.approved_by_id, OLD.approved_at, OLD.decision_note),
            'a decision stays as it was made');
        PERFORM finance_refuse_if(
            NEW.status = 'EXECUTED' AND NEW.executed_by_id IS DISTINCT FROM app_actor_id(),
            'a payment names the person who made it');
    END IF;
"""

GUARD_LINE = """
    IF TG_OP = 'DELETE' THEN
        PERFORM finance_refuse_if(OLD.archived_at IS NULL, 'only an archived budget line is deleted');
    ELSIF TG_OP = 'INSERT' THEN
        $starts_by_creator
        $starts_active
    ELSE
        $counts_a_version
        $archived_stays
        $archived_by_actor
        PERFORM finance_refuse_if(
            OLD.archived_at IS NULL AND NEW.archived_at IS NOT NULL AND (
                EXISTS (SELECT 1 FROM finance_financialrecord r
                        WHERE r.budget_line_id = NEW.id AND r.archived_at IS NULL)
                OR EXISTS (SELECT 1 FROM finance_missionallocation a
                           WHERE a.budget_line_id = NEW.id AND a.archived_at IS NULL)
            ),
            'a budget line in use stays active');
    END IF;
"""

GUARD_RECORD = """
    IF TG_OP = 'INSERT' THEN
        $starts_by_creator
        $starts_active
    ELSE
        $counts_a_version
        $archived_stays
        $archived_by_actor
        PERFORM finance_refuse_if(
            OLD.receipt_document_id IS NOT NULL AND NEW.receipt_document_id IS NULL,
            'a receipt can be replaced but not taken away');
    END IF;
    IF TG_OP = 'INSERT' OR NEW.occurred_on IS DISTINCT FROM OLD.occurred_on THEN
        PERFORM finance_refuse_if(
            NEW.occurred_on > (now() AT TIME ZONE 'Africa/Nairobi')::date, 'a payment is never in the future');
    END IF;
    $line_in_use
"""

CONTENT = (
    "budget_line_id, {0}.recipient_kind, {0}.beneficiary_id, {0}.school_id, {0}.need_label, {0}.recipient_count, "
    "{0}.support_kind, {0}.description, {0}.currency, {0}.amount_minor"
)
NEW_CONTENT, OLD_CONTENT = (f"({side}.{CONTENT.format(side)})" for side in ("NEW", "OLD"))
# Everything a merge of two records of one person must leave alone.
UNTOUCHED_BY_A_MERGE = (
    "to_jsonb({0}) - ARRAY['beneficiary_id', 'description', 'withdrawal_reason', 'archive_reason', 'version', "
    "'updated_at']"
)
GUARD_ALLOCATION = """
    IF TG_OP = 'DELETE' THEN
        PERFORM finance_refuse_if(
            OLD.archived_at IS NULL OR OLD.status <> 'DRAFT', 'only an archived draft is deleted');
    ELSIF TG_OP = 'INSERT' THEN
        $starts_by_creator
        $starts_active
        PERFORM finance_refuse_if(
            NEW.status <> 'DRAFT' OR NEW.withdrawn_by_id IS NOT NULL
            OR NEW.drafted_by_ids IS DISTINCT FROM ARRAY[app_actor_id()],
            'an allocation starts as a draft by one person');
        $line_in_use
    ELSE
        PERFORM finance_refuse_if(OLD.status = 'DISBURSED', 'a paid allocation never changes');
        $counts_a_version
        PERFORM finance_refuse_if(
            NEW.drafted_by_ids IS DISTINCT FROM OLD.drafted_by_ids
            AND NEW.drafted_by_ids IS DISTINCT FROM OLD.drafted_by_ids || app_actor_id(),
            'the people who drafted it are only ever added to');
        merging := caller_system = 'on' AND NEW.beneficiary_id IS DISTINCT FROM OLD.beneficiary_id
            AND $new_untouched = $old_untouched;
        IF NOT merging THEN
            $archived_stays
            $archived_by_actor
            PERFORM finance_refuse_if(
                (OLD.status, NEW.status) NOT IN (
                    ('DRAFT', 'DRAFT'), ('DRAFT', 'APPROVED'), ('APPROVED', 'DRAFT'), ('APPROVED', 'APPROVED'),
                    ('APPROVED', 'DISBURSED')
                ),
                'an allocation is drafted, then approved, then paid');
            IF $new_content IS DISTINCT FROM $old_content THEN
                PERFORM finance_refuse_if(
                    OLD.status <> 'DRAFT' OR NEW.status <> 'DRAFT', 'withdraw the approval before changing it');
                PERFORM finance_refuse_if(
                    app_actor_id() IS NULL OR NOT (app_actor_id() = ANY (NEW.drafted_by_ids)),
                    'whoever changes it counts among its drafters');
            END IF;
            PERFORM finance_refuse_if(
                NEW.status <> 'DRAFT'
                AND (NEW.approved_by_id, NEW.approved_at) IS DISTINCT FROM (OLD.approved_by_id, OLD.approved_at)
                AND (OLD.status <> 'DRAFT' OR NEW.approved_by_id IS DISTINCT FROM app_actor_id()),
                'an approval names the person who gave it');
            PERFORM finance_refuse_if(
                OLD.status = 'APPROVED' AND NEW.status = 'DRAFT'
                AND (NEW.withdrawn_by_id IS DISTINCT FROM app_actor_id()
                     OR NEW.withdrawn_at IS NOT DISTINCT FROM OLD.withdrawn_at),
                'withdrawing an approval names the person who did it');
            PERFORM finance_refuse_if(
                NOT (OLD.status = 'APPROVED' AND NEW.status = 'DRAFT') AND NEW.withdrawn_by_id IS NOT NULL
                AND (NEW.withdrawn_by_id, NEW.withdrawn_at) IS DISTINCT FROM (OLD.withdrawn_by_id, OLD.withdrawn_at),
                'only withdrawing an approval records a withdrawal');
            PERFORM finance_refuse_if(
                NEW.status = 'DISBURSED' AND NEW.disbursed_by_id IS DISTINCT FROM app_actor_id(),
                'a payment names the person who made it');
        END IF;
        $line_in_use
    END IF;
"""

GUARD_MOVEMENT = """
    PERFORM finance_refuse_if(
        NEW.recorded_by_id IS DISTINCT FROM app_actor_id(), 'a movement names the person who recorded it');
"""

# (table, function, events, variables, body)
GUARDS = [
    (POOL, "finance_guard_pool", "INSERT OR UPDATE", "", GUARD_POOL),
    (
        WITHDRAWAL,
        "finance_guard_withdrawal",
        "INSERT OR UPDATE",
        "pool_archived_at timestamptz;",
        GUARD_WITHDRAWAL,
    ),
    (LINE, "finance_guard_line", "INSERT OR UPDATE OR DELETE", "", GUARD_LINE),
    (RECORD, "finance_guard_record", "INSERT OR UPDATE", "line_archived_at timestamptz;", GUARD_RECORD),
    (
        ALLOCATION,
        "finance_guard_allocation",
        "INSERT OR UPDATE OR DELETE",
        "line_archived_at timestamptz; merging boolean;",
        GUARD_ALLOCATION,
    ),
    (MOVEMENT, "finance_guard_movement", "INSERT", "", GUARD_MOVEMENT),
]

RECONCILE_BALANCE = """
    IF TG_TABLE_NAME = 'finance_fundpool' THEN
        pool := NEW.id;
    ELSE
        pool := NEW.fund_pool_id;
    END IF;
    IF pool IS NOT NULL THEN
        SELECT p.balance_minor INTO held FROM finance_fundpool p WHERE p.id = pool;
        SELECT COALESCE(sum(m.delta_minor), 0) INTO moved FROM finance_fundmovement m WHERE m.fund_pool_id = pool;
        IF held IS DISTINCT FROM moved OR held < 0 THEN
            RAISE EXCEPTION 'a pool holds what its movements add up to'
                USING ERRCODE = '23514', CONSTRAINT = 'finance_pool_balance_reconciles';
        END IF;
    END IF;
"""
RECONCILE_GROUP = """
    SELECT count(*) AS legs, sum(m.delta_minor) AS total, count(DISTINCT m.currency) AS currencies,
           count(DISTINCT m.allocation_id) AS allocations,
           count(*) FILTER (WHERE m.kind = 'POOL_ALLOCATION_DEBIT') AS debits,
           count(*) FILTER (WHERE m.kind = 'ALLOCATION_DISBURSEMENT') AS payments
    INTO moved FROM finance_fundmovement m WHERE m.transfer_group_id = NEW.transfer_group_id;
    IF NEW.allocation_id IS NOT NULL THEN
        SELECT a.status, a.amount_minor, a.currency, a.disbursed_by_id INTO allocated
        FROM finance_missionallocation a WHERE a.id = NEW.allocation_id;
        balanced := (moved.legs, moved.total, moved.currencies, moved.allocations, moved.debits, moved.payments)
                IS NOT DISTINCT FROM (2, 0, 1, 1, 1, 1)
            AND (allocated.status, allocated.amount_minor, allocated.currency, allocated.disbursed_by_id)
                IS NOT DISTINCT FROM ('DISBURSED', abs(NEW.delta_minor), NEW.currency, NEW.recorded_by_id);
    ELSIF NEW.withdrawal_id IS NOT NULL THEN
        SELECT w.status, w.amount_minor, w.currency, w.fund_pool_id, w.executed_by_id INTO withdrawn
        FROM finance_fundpoolwithdrawal w WHERE w.id = NEW.withdrawal_id;
        balanced := moved.legs = 1
            AND (withdrawn.status, withdrawn.amount_minor, withdrawn.currency, withdrawn.fund_pool_id,
                 withdrawn.executed_by_id)
                IS NOT DISTINCT FROM ('EXECUTED', -NEW.delta_minor, NEW.currency, NEW.fund_pool_id,
                                      NEW.recorded_by_id);
    ELSE
        balanced := moved.legs = 1;
    END IF;
    IF balanced IS NOT TRUE THEN
        RAISE EXCEPTION 'the legs of a movement belong together and add up'
            USING ERRCODE = '23514', CONSTRAINT = 'finance_transfer_group_reconciles';
    END IF;
"""
CHECK_PAID = """
    IF NOT EXISTS (
        SELECT 1 FROM finance_fundmovement m
        WHERE (TG_TABLE_NAME = 'finance_missionallocation' AND m.allocation_id = NEW.id AND m.kind = 'ALLOCATION_DISBURSEMENT')
           OR (TG_TABLE_NAME = 'finance_fundpoolwithdrawal' AND m.withdrawal_id = NEW.id)
    ) THEN
        RAISE EXCEPTION 'money that was paid has its movement'
            USING ERRCODE = '23514', CONSTRAINT = 'finance_payment_has_its_movement';
    END IF;
"""
# (function, variables, body)
RECONCILERS = [
    ("finance_reconcile_pool_balance", "pool uuid; held bigint; moved numeric;", RECONCILE_BALANCE),
    (
        "finance_reconcile_transfer_group",
        "moved record; allocated record; withdrawn record; balanced boolean;",
        RECONCILE_GROUP,
    ),
    ("finance_check_paid", "", CHECK_PAID),
]
# (trigger, table, events, condition, function); each runs once the whole change is in place.
AT_COMMIT = [
    ("finance_pool_reconciles", POOL, "INSERT OR UPDATE OF balance_minor", "", "finance_reconcile_pool_balance"),
    ("finance_movement_reconciles_pool", MOVEMENT, "INSERT", "", "finance_reconcile_pool_balance"),
    ("finance_movement_reconciles_group", MOVEMENT, "INSERT", "", "finance_reconcile_transfer_group"),
    (
        "finance_allocation_paid",
        ALLOCATION,
        "UPDATE OF status",
        "WHEN (NEW.status = 'DISBURSED')",
        "finance_check_paid",
    ),
    (
        "finance_withdrawal_paid",
        WITHDRAWAL,
        "UPDATE OF status",
        "WHEN (NEW.status = 'EXECUTED')",
        "finance_check_paid",
    ),
]


SHARED = {
    "starts_by_creator": STARTS.format(person="NEW.created_by_id"),
    "starts_by_requester": STARTS.format(person="NEW.requested_by_id"),
    "starts_active": STARTS_ACTIVE,
    "counts_a_version": COUNTS_A_VERSION,
    "archived_by_actor": ARCHIVED_BY_ACTOR,
    "archived_stays": ARCHIVED_STAYS,
    "line_in_use": LINE_IN_USE,
    "new_content": NEW_CONTENT,
    "old_content": OLD_CONTENT,
    "new_untouched": UNTOUCHED_BY_A_MERGE.format("NEW"),
    "old_untouched": UNTOUCHED_BY_A_MERGE.format("OLD"),
}


def _function(name: str, variables: str, body: str) -> str:
    """A trigger function that reads with system rights and hands the caller's setting back."""
    return f"""
    CREATE FUNCTION {name}() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    DECLARE
        caller_system text := COALESCE(current_setting('app.is_system', true), '');
        {variables}
    BEGIN
        PERFORM set_config('app.is_system', 'on', true);
        {Template(body).substitute(SHARED)}
        PERFORM set_config('app.is_system', caller_system, true);
        RETURN COALESCE(NEW, OLD);
    END;
    $$
    """


Statements = tuple[list[str], list[str]]


def _own_rules() -> Statements:
    keys = [(table, f"{table}_{name}", *rest) for table, name, *rest in COMPOSITE_KEYS]
    forward = [
        REFUSE_IF,
        *(
            f"ALTER TABLE {table} ADD CONSTRAINT {name} FOREIGN KEY ({columns}) "
            f"REFERENCES {target} ({target_columns}) DEFERRABLE INITIALLY DEFERRED"
            for table, name, columns, target, target_columns in keys
        ),
        *(f"ALTER TABLE {ALLOCATION} ADD CONSTRAINT {name} CHECK ({condition})" for name, condition in CHECKS),
        *(_function(name, variables, body) for _, name, _, variables, body in GUARDS),
        *(
            f"CREATE TRIGGER {name} BEFORE {events} ON {table} FOR EACH ROW EXECUTE FUNCTION {name}()"
            for table, name, events, _, _ in GUARDS
        ),
        *(_function(*reconciler) for reconciler in RECONCILERS),
        *(
            f"CREATE CONSTRAINT TRIGGER {trigger} AFTER {events} ON {table} DEFERRABLE INITIALLY DEFERRED "
            f"FOR EACH ROW {condition} EXECUTE FUNCTION {function}()"
            for trigger, table, events, condition, function in AT_COMMIT
        ),
        *(f"REVOKE ALL ON FUNCTION {name}() FROM PUBLIC" for _, name, *_ in GUARDS),
        *(f"REVOKE ALL ON FUNCTION {name}() FROM PUBLIC" for name, _, _ in RECONCILERS),
    ]
    reverse = [
        *(f"DROP TRIGGER IF EXISTS {trigger} ON {table}" for trigger, table, *_ in AT_COMMIT),
        *(f"DROP FUNCTION IF EXISTS {name}()" for name, _, _ in RECONCILERS),
        *(f"DROP TRIGGER IF EXISTS {name} ON {table}" for table, name, *_ in GUARDS),
        *(f"DROP FUNCTION IF EXISTS {name}()" for _, name, *_ in GUARDS),
        *(f"ALTER TABLE {ALLOCATION} DROP CONSTRAINT IF EXISTS {name}" for name, _ in CHECKS),
        *(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {name}" for table, name, *_ in reversed(keys)),
        "DROP FUNCTION IF EXISTS finance_refuse_if(boolean, text)",
    ]
    return forward, reverse


STEPS: list[Statements] = [
    _own_rules(),
    *(fixed_columns(table, columns, even_for_the_system=True) for table, columns in FIXED.items()),
    append_only_sql(MOVEMENT),
    *(secure_table(table, policies) for table, policies in POLICIES.items()),
]


def _run(schema_editor: BaseDatabaseSchemaEditor, statements: list[str]) -> None:
    if schema_editor.connection.vendor != "postgresql":
        return
    for statement in statements:
        schema_editor.execute(statement, params=None)


def forward(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    for statements, _ in STEPS:
        _run(schema_editor, statements)


def reverse(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    for _, statements in reversed(STEPS):
        _run(schema_editor, statements)


class Migration(migrations.Migration):
    dependencies = [
        ("finance", "0001_initial"),
        ("identity", "0010_idempotency_needs_usable_account"),
        ("platform", "0005_generic_append_only_guard"),
        ("schools", "0002_row_access"),
    ]

    operations = [migrations.RunPython(forward, reverse)]

"""Composite keys, contributor and approval rules, and row-level security for finance tables."""

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from apps.platform.db.append_only import append_only_sql
from apps.platform.db.row_policies import IS_ACTOR, Policy, covers_scope, holds_org_wide, role_array, secure_table

# Fixed copies of the role sets, so this migration behaves the same if the policy changes; a test compares them.
VIEWERS = (
    "System Admin",
    "Leadership coordinator",
    "Event coordinator",
    "Mission coordinator",
    "Retreat coordinator",
    "US board liaison",
)
BUDGET_EDITORS = ("System Admin", "Mission coordinator", "Event coordinator")
ALLOCATION_EDITORS = ("System Admin", "Mission coordinator")
POOL_MANAGERS = ("System Admin", "Leadership coordinator")


LINE_EDITORS = tuple(dict.fromkeys((*BUDGET_EDITORS, *POOL_MANAGERS)))
LINE_VISIBLE = "EXISTS (SELECT 1 FROM finance_eventbudgetline l WHERE l.id = budget_line_id)"
TABLES = (
    secure_table(
        "finance_fundpool",
        [
            Policy("read", "SELECT", holds_org_wide(VIEWERS)),
            Policy("insert", "INSERT", check=holds_org_wide(POOL_MANAGERS)),
            Policy("update", "UPDATE", holds_org_wide(POOL_MANAGERS), holds_org_wide(POOL_MANAGERS)),
        ],
        system=("SELECT", "INSERT", "UPDATE"),
    ),
    secure_table(
        "finance_eventbudgetline",
        [
            Policy("read", "SELECT", covers_scope("EVENT", "event_id", VIEWERS)),
            Policy("insert", "INSERT", check=covers_scope("EVENT", "event_id", BUDGET_EDITORS)),
            Policy(
                "update",
                "UPDATE",
                covers_scope("EVENT", "event_id", LINE_EDITORS),
                covers_scope("EVENT", "event_id", LINE_EDITORS),
            ),
        ],
        system=("SELECT", "INSERT", "UPDATE"),
    ),
    secure_table(
        "finance_missionallocation",
        [
            Policy("read", "SELECT", covers_scope("EVENT", "event_id", VIEWERS)),
            Policy("insert", "INSERT", check=covers_scope("EVENT", "event_id", ALLOCATION_EDITORS)),
            Policy(
                "update",
                "UPDATE",
                covers_scope("EVENT", "event_id", ALLOCATION_EDITORS),
                covers_scope("EVENT", "event_id", ALLOCATION_EDITORS),
            ),
        ],
        system=("SELECT", "INSERT", "UPDATE"),
    ),
    secure_table(
        "finance_fundmovement",
        [
            Policy("read", "SELECT", f"({holds_org_wide(VIEWERS)} OR {LINE_VISIBLE})"),
            Policy("insert", "INSERT", check=f"(actor_id = {IS_ACTOR} AND {holds_org_wide(POOL_MANAGERS)})"),
        ],
        system=("SELECT", "INSERT"),
    ),
)

KEYS = {
    "finance_line_pool_same_currency": (
        "finance_eventbudgetline",
        "FOREIGN KEY (fund_pool_id, currency) REFERENCES finance_fundpool (id, currency)",
    ),
    "finance_allocation_line_same_event_and_currency": (
        "finance_missionallocation",
        "FOREIGN KEY (budget_line_id, event_id, currency) REFERENCES finance_eventbudgetline (id, event_id, currency)",
    ),
    "finance_allocation_school_registered": (
        "finance_missionallocation",
        "FOREIGN KEY (school_id, school_kind) REFERENCES identity_scopenode (id, kind)",
    ),
}
# An approver or a list left empty would slip past a plain comparison, so both are ruled out on their own.
CHECKS = {
    "finance_allocation_contributors_present": (
        "cardinality(contributor_user_ids) > 0 AND array_position(contributor_user_ids, NULL) IS NULL"
    ),
    "finance_allocation_approver_not_contributor": (
        "approved_by_id IS NULL OR approved_by_id <> ALL (contributor_user_ids)"
    ),
}

# The movements behind each status, in alphabetical order. Anything else on an allocation's ledger is refused.
LEDGER_OF_STATUS = {
    "DRAFT": ("",),
    "DISCARDED": ("",),
    "APPROVED": ("RESERVE",),
    "PAID": ("RESERVE,SPEND",),
    "REVERSED": ("RELEASE,RESERVE", "REFUND,RESERVE,SPEND"),
}
LEGAL_LEDGERS = ", ".join(f"('{status}', '{kinds}')" for status, sets in LEDGER_OF_STATUS.items() for kinds in sets)

FUNCTIONS = {
    "finance_guard_allocation": """
    CREATE OR REPLACE FUNCTION finance_guard_allocation() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
    DECLARE
        previous text := COALESCE(current_setting('app.is_system', true), '');
        actor uuid := app_actor_id();
        moved boolean;
    BEGIN
        IF actor IS NULL THEN
            RAISE EXCEPTION 'an allocation changes only on behalf of a person' USING ERRCODE = '42501';
        END IF;
        IF NOT app_has_grant('EVENT', NEW.event_id, @ALLOCATION_EDITORS@) THEN
            RAISE EXCEPTION 'changing an allocation needs authority over its mission' USING ERRCODE = '42501';
        END IF;
        IF TG_OP = 'INSERT' THEN
            IF NEW.status <> 'DRAFT' THEN
                RAISE EXCEPTION 'an allocation starts as a draft' USING ERRCODE = '23514';
            END IF;
            NEW.contributor_user_ids := ARRAY[actor];
            RETURN NEW;
        END IF;
        IF NEW.event_id <> OLD.event_id THEN
            RAISE EXCEPTION 'an allocation stays with its event' USING ERRCODE = '42501';
        END IF;
        IF NOT (OLD.contributor_user_ids <@ COALESCE(NEW.contributor_user_ids, '{}')) THEN
            RAISE EXCEPTION 'a contributor cannot be removed' USING ERRCODE = '42501';
        END IF;
        NEW.contributor_user_ids := OLD.contributor_user_ids;
        IF (NEW.amount_minor, NEW.budget_line_id, NEW.currency, NEW.purpose, NEW.support_kind, NEW.recipient_kind,
            NEW.beneficiary_id, NEW.school_id, NEW.need, NEW.people_count)
           IS DISTINCT FROM
           (OLD.amount_minor, OLD.budget_line_id, OLD.currency, OLD.purpose, OLD.support_kind, OLD.recipient_kind,
            OLD.beneficiary_id, OLD.school_id, OLD.need, OLD.people_count) THEN
            IF OLD.status <> 'DRAFT' OR NEW.status <> 'DRAFT' THEN
                RAISE EXCEPTION 'only a draft allocation can be edited' USING ERRCODE = '42501';
            END IF;
            IF actor <> ALL (OLD.contributor_user_ids) THEN
                NEW.contributor_user_ids := OLD.contributor_user_ids || actor;
            END IF;
        END IF;
        IF NEW.closed_reason IS DISTINCT FROM OLD.closed_reason
           AND (NEW.status = OLD.status OR NEW.status NOT IN ('REVERSED', 'DISCARDED')) THEN
            RAISE EXCEPTION 'the reason is given once, when the allocation is closed' USING ERRCODE = '42501';
        END IF;
        IF NEW.status = OLD.status THEN
            IF (NEW.approved_by_id, NEW.approved_at) IS DISTINCT FROM (OLD.approved_by_id, OLD.approved_at) THEN
                RAISE EXCEPTION 'an approval never changes' USING ERRCODE = '42501';
            END IF;
            RETURN NEW;
        END IF;
        IF (OLD.status, NEW.status) NOT IN (
            ('DRAFT', 'APPROVED'), ('DRAFT', 'DISCARDED'), ('APPROVED', 'PAID'), ('APPROVED', 'REVERSED'),
            ('PAID', 'REVERSED')
        ) THEN
            RAISE EXCEPTION 'an allocation cannot go from % to %', OLD.status, NEW.status USING ERRCODE = '23514';
        END IF;
        IF (NEW.status = 'PAID' OR OLD.status = 'PAID') AND actor = ANY (OLD.contributor_user_ids) THEN
            RAISE EXCEPTION 'a contributor cannot record or take back the payment' USING ERRCODE = '42501';
        END IF;
        IF NEW.status = 'APPROVED' THEN
            IF NEW.approved_by_id IS DISTINCT FROM actor THEN
                RAISE EXCEPTION 'an approval is recorded by the approver' USING ERRCODE = '42501';
            END IF;
        ELSIF (NEW.approved_by_id, NEW.approved_at) IS DISTINCT FROM (OLD.approved_by_id, OLD.approved_at) THEN
            RAISE EXCEPTION 'an approval never changes' USING ERRCODE = '42501';
        END IF;
        IF NEW.status <> 'DISCARDED' THEN
            PERFORM set_config('app.is_system', 'on', true);
            SELECT EXISTS (
                SELECT 1 FROM finance_fundmovement m
                WHERE m.allocation_id = NEW.id AND m.amount_minor = NEW.amount_minor AND m.kind = (
                    CASE WHEN NEW.status = 'APPROVED' THEN 'RESERVE'
                         WHEN NEW.status = 'PAID' THEN 'SPEND'
                         WHEN OLD.status = 'PAID' THEN 'REFUND'
                         ELSE 'RELEASE' END)
            ) INTO moved;
            PERFORM set_config('app.is_system', previous, true);
            IF NOT moved THEN
                RAISE EXCEPTION 'no movement of money supports the status %', NEW.status USING ERRCODE = '23514';
            END IF;
        END IF;
        RETURN NEW;
    END;
    $$
    """,
    "finance_guard_pool": """
    CREATE OR REPLACE FUNCTION finance_guard_pool() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
    BEGIN
        IF NEW.currency <> OLD.currency THEN
            RAISE EXCEPTION 'a fund pool keeps its currency' USING ERRCODE = '42501';
        END IF;
        RETURN NEW;
    END;
    $$
    """,
    # Money already committed stays with the pool it came from, or a reversal would credit another one.
    "finance_guard_line": """
    CREATE OR REPLACE FUNCTION finance_guard_line() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
    DECLARE
        may_commit boolean := app_is_system() OR app_has_org_grant(@POOL_MANAGERS@);
    BEGIN
        IF TG_OP = 'INSERT' THEN
            IF NEW.fund_pool_id IS NOT NULL AND NOT may_commit THEN
                RAISE EXCEPTION 'attaching a fund pool needs authority over pools' USING ERRCODE = '42501';
            END IF;
            RETURN NEW;
        END IF;
        IF NOT may_commit AND (NEW.fund_pool_id IS DISTINCT FROM OLD.fund_pool_id
            OR (OLD.fund_pool_id IS NOT NULL AND NEW.planned_minor > OLD.planned_minor)) THEN
            RAISE EXCEPTION 'committing more of a pool needs authority over pools' USING ERRCODE = '42501';
        END IF;
        IF NEW.event_id <> OLD.event_id OR NEW.currency <> OLD.currency THEN
            RAISE EXCEPTION 'a budget line keeps its event and currency' USING ERRCODE = '42501';
        END IF;
        IF NEW.fund_pool_id IS DISTINCT FROM OLD.fund_pool_id AND OLD.reserved_minor + OLD.spent_minor > 0 THEN
            RAISE EXCEPTION 'a budget line with committed money keeps its pool' USING ERRCODE = '23514';
        END IF;
        RETURN NEW;
    END;
    $$
    """,
    "finance_guard_movement": """
    CREATE OR REPLACE FUNCTION finance_guard_movement() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
    DECLARE
        previous text := COALESCE(current_setting('app.is_system', true), '');
        fits boolean;
        repeats boolean;
    BEGIN
        IF app_actor_id() IS NULL OR NEW.actor_id IS DISTINCT FROM app_actor_id() THEN
            RAISE EXCEPTION 'a movement is recorded by the person making it' USING ERRCODE = '42501';
        END IF;
        IF NEW.allocation_id IS NULL THEN
            RETURN NEW;
        END IF;
        PERFORM set_config('app.is_system', 'on', true);
        -- Held first, so two movements of one allocation are judged one after the other.
        PERFORM 1 FROM finance_missionallocation a WHERE a.id = NEW.allocation_id FOR NO KEY UPDATE;
        SELECT EXISTS (
            SELECT 1 FROM finance_fundmovement m
            WHERE m.allocation_id = NEW.allocation_id
              AND (NEW.kind, m.kind) IN (('RELEASE', 'SPEND'), ('SPEND', 'RELEASE'), ('REFUND', 'RELEASE'))
        ) INTO repeats;
        SELECT EXISTS (
            SELECT 1 FROM finance_missionallocation a JOIN finance_eventbudgetline l ON l.id = a.budget_line_id
            WHERE a.id = NEW.allocation_id AND a.budget_line_id = NEW.budget_line_id
              AND l.fund_pool_id = NEW.fund_pool_id AND a.amount_minor = NEW.amount_minor
              AND (a.status, NEW.kind) IN (
                  ('DRAFT', 'RESERVE'), ('APPROVED', 'SPEND'), ('APPROVED', 'RELEASE'), ('PAID', 'REFUND'))
        ) INTO fits;
        PERFORM set_config('app.is_system', previous, true);
        IF repeats THEN
            RAISE EXCEPTION 'a reservation is either spent or released, never both' USING ERRCODE = '23514';
        END IF;
        IF NOT fits THEN
            RAISE EXCEPTION 'the movement does not fit its allocation, line and pool' USING ERRCODE = '23514';
        END IF;
        RETURN NEW;
    END;
    $$
    """,
    # Runs once the whole change is written: balances equal the movements, and an allocation's movements are
    # exactly those its status stands for.
    "finance_check_ledger": """
    CREATE OR REPLACE FUNCTION finance_check_ledger() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
    DECLARE
        previous text := COALESCE(current_setting('app.is_system', true), '');
        pool uuid;
        line uuid;
        allocation uuid;
        agrees boolean := true;
    BEGIN
        IF TG_TABLE_NAME = 'finance_fundpool' THEN
            pool := NEW.id;
        ELSIF TG_TABLE_NAME = 'finance_eventbudgetline' THEN
            line := NEW.id;
        ELSIF TG_TABLE_NAME = 'finance_missionallocation' THEN
            allocation := NEW.id;
        ELSE
            allocation := NEW.allocation_id;
            pool := NEW.fund_pool_id;
            line := NEW.budget_line_id;
        END IF;
        PERFORM set_config('app.is_system', 'on', true);
        IF pool IS NOT NULL THEN
            SELECT (p.pool_balance_minor, p.reserved_minor, p.spent_minor) = (
                SELECT COALESCE(sum(CASE m.kind WHEN 'DEPOSIT' THEN m.amount_minor
                                                WHEN 'WITHDRAWAL' THEN -m.amount_minor ELSE 0 END), 0),
                       COALESCE(sum(CASE m.kind WHEN 'RESERVE' THEN m.amount_minor
                                                WHEN 'RELEASE' THEN -m.amount_minor
                                                WHEN 'SPEND' THEN -m.amount_minor ELSE 0 END), 0),
                       COALESCE(sum(CASE m.kind WHEN 'SPEND' THEN m.amount_minor
                                                WHEN 'REFUND' THEN -m.amount_minor ELSE 0 END), 0)
                FROM finance_fundmovement m WHERE m.fund_pool_id = p.id
            ) INTO agrees FROM finance_fundpool p WHERE p.id = pool;
        END IF;
        IF agrees AND line IS NOT NULL THEN
            SELECT (l.reserved_minor, l.spent_minor) = (
                SELECT COALESCE(sum(CASE m.kind WHEN 'RESERVE' THEN m.amount_minor
                                                WHEN 'RELEASE' THEN -m.amount_minor
                                                WHEN 'SPEND' THEN -m.amount_minor ELSE 0 END), 0),
                       COALESCE(sum(CASE m.kind WHEN 'SPEND' THEN m.amount_minor
                                                WHEN 'REFUND' THEN -m.amount_minor ELSE 0 END), 0)
                FROM finance_fundmovement m WHERE m.budget_line_id = l.id
            ) INTO agrees FROM finance_eventbudgetline l WHERE l.id = line;
        END IF;
        IF agrees AND allocation IS NOT NULL THEN
            SELECT (a.status, (
                SELECT COALESCE(string_agg(m.kind, ',' ORDER BY m.kind COLLATE "C"), '')
                FROM finance_fundmovement m WHERE m.allocation_id = a.id
            )) IN (@LEGAL_LEDGERS@) INTO agrees FROM finance_missionallocation a WHERE a.id = allocation;
        END IF;
        PERFORM set_config('app.is_system', previous, true);
        IF agrees IS NOT TRUE THEN
            RAISE EXCEPTION 'balances and movements do not agree' USING ERRCODE = '23514';
        END IF;
        RETURN NULL;
    END;
    $$
    """,
}
TRIGGERS = {
    "finance_allocation_guard": ("finance_missionallocation", "BEFORE INSERT OR UPDATE", "finance_guard_allocation"),
    "finance_pool_guard": ("finance_fundpool", "BEFORE UPDATE", "finance_guard_pool"),
    "finance_line_guard": ("finance_eventbudgetline", "BEFORE INSERT OR UPDATE", "finance_guard_line"),
    "finance_movement_guard": ("finance_fundmovement", "BEFORE INSERT", "finance_guard_movement"),
}
# Deferred, because the balances and the movement that explains them are separate statements.
LEDGER_CHECKS = {
    "finance_pool_ledger": ("finance_fundpool", "AFTER INSERT OR UPDATE"),
    "finance_line_ledger": ("finance_eventbudgetline", "AFTER INSERT OR UPDATE"),
    "finance_movement_ledger": ("finance_fundmovement", "AFTER INSERT"),
    "finance_allocation_ledger": ("finance_missionallocation", "AFTER INSERT OR UPDATE"),
}
FILLED_IN = {
    "@POOL_MANAGERS@": role_array(POOL_MANAGERS),
    "@ALLOCATION_EDITORS@": role_array(ALLOCATION_EDITORS),
    "@LEGAL_LEDGERS@": LEGAL_LEDGERS,
}


def _filled_in(function: str) -> str:
    for name, value in FILLED_IN.items():
        function = function.replace(name, value)
    return function


LEDGER_FORWARD, LEDGER_REVERSE = append_only_sql("finance_fundmovement")

FORWARD_SQL = [
    *(f"ALTER TABLE {table} ADD CONSTRAINT {name} {key} ON DELETE RESTRICT" for name, (table, key) in KEYS.items()),
    *(
        f"ALTER TABLE finance_missionallocation ADD CONSTRAINT {name} CHECK ({condition})"
        for name, condition in CHECKS.items()
    ),
    *(_filled_in(function) for function in FUNCTIONS.values()),
    *(
        f"CREATE TRIGGER {name} {when} ON {table} FOR EACH ROW EXECUTE FUNCTION {function}()"
        for name, (table, when, function) in TRIGGERS.items()
    ),
    *(
        f"CREATE CONSTRAINT TRIGGER {name} {when} ON {table} DEFERRABLE INITIALLY DEFERRED "
        "FOR EACH ROW EXECUTE FUNCTION finance_check_ledger()"
        for name, (table, when) in LEDGER_CHECKS.items()
    ),
    *LEDGER_FORWARD,
    *(statement for forward, _ in TABLES for statement in forward),
]
REVERSE_SQL = [
    *(statement for _, reverse in TABLES for statement in reverse),
    *LEDGER_REVERSE,
    *(f"DROP TRIGGER IF EXISTS {name} ON {table}" for name, (table, _when) in LEDGER_CHECKS.items()),
    *(f"DROP TRIGGER IF EXISTS {name} ON {table}" for name, (table, _when, _function) in TRIGGERS.items()),
    *(f"DROP FUNCTION IF EXISTS {name}()" for name in FUNCTIONS),
    *(f"ALTER TABLE finance_missionallocation DROP CONSTRAINT IF EXISTS {name}" for name in CHECKS),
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
        ("finance", "0001_initial"),
        ("missions", "0002_mission_rules"),
        ("identity", "0008_scope_lookup_rights"),
        ("platform", "0005_generic_append_only_guard"),
    ]

    operations = [migrations.RunPython(forward, reverse)]

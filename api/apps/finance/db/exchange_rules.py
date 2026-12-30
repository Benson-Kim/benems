"""What exchange rates, wires between currencies and cost-basis lots must satisfy, whichever code writes them.

Whoever may see the fund pools may read these tables. Every change runs with the server's rights once the person has
been authorized, and the guards below name that person all the same.

Money is checked again at commit: what is left of a pool's lots is its balance, and what is left of a lot is what it
started with less what payments took and plus what refunds put back, in all three measures.

A database that has been migrated already ran these statements, so changing them takes a migration of its own.
"""

from __future__ import annotations

from apps.finance.db.row_access import RECONCILE_GROUP, TRANSFER_GROUP
from apps.platform.db.append_only import append_only_sql
from apps.platform.db.guards import guard_sql
from apps.platform.db.row_policies import Policy, fixed_columns, holds_org_wide, secure_table

POOL = "finance_fundpool"
MOVEMENT = "finance_fundmovement"
ENTRY = "finance_journalbatch"
QUOTE = "finance_fxratequote"
TRANSFER = "finance_fxconversiontransfer"
LOT = "finance_fxlot"
CONSUMPTION = "finance_fxlotconsumption"
RESTORATION = "finance_fxlotrestoration"

# Fixed copies of domain rules and of the policy's roles, so an applied migration never changes meaning; tests
# compare them.
POOL_VIEW = ("System Admin", "Leadership coordinator")
SCALE = 100_000_000
REVIEWED_BPS = 500
QUOTE_AGE_DAYS = 3
LOT_FILLFACTOR = 85
# Two rates of one pair recorded at one moment cannot see each other, so they take turns.
_PAIR_LOCK = "pg_advisory_xact_lock(hashtextextended('finance:exchange-rate:' || {pair}, 0))"

# Of two rates for one day, the one that came into use last replaced the other.
_LATEST = "q.effective_date DESC, COALESCE(q.approved_at, q.created_at) DESC, q.id DESC"

_READ = [Policy("read", "SELECT", holds_org_wide(POOL_VIEW))]
_KEPT = ("SELECT", "INSERT", "UPDATE")
SECURED = [
    secure_table(QUOTE, _READ, system=_KEPT),
    secure_table(TRANSFER, _READ, system=_KEPT),
    secure_table(LOT, _READ, system=_KEPT),
    # The server's own work reaches these rows for every command, so the append-only trigger refuses out loud.
    secure_table(CONSUMPTION, _READ),
    secure_table(RESTORATION, _READ),
]
APPEND_ONLY = [append_only_sql(CONSUMPTION), append_only_sql(RESTORATION)]
FIXED = [
    fixed_columns(table, columns, even_for_the_system=True)
    for table, columns in {
        QUOTE: (
            "id",
            "base_currency",
            "quote_currency",
            "rate_scaled",
            "effective_date",
            "quote_source",
            "prior_quote_id",
            "prior_rate_scaled",
            "needs_approval",
            "recorded_by_id",
            "created_at",
        ),
        TRANSFER: (
            "id",
            "source_pool_id",
            "source_currency",
            "dest_pool_id",
            "dest_currency",
            "rate_quote_id",
            "rate_scaled",
            "functional_quote_id",
            "functional_rate_scaled",
            "source_debited_minor",
            "source_wire_fee_minor",
            "intermediary_fee_minor",
            "net_converted_minor",
            "gross_dest_minor",
            "dest_receiving_fee_minor",
            "settled_dest_minor",
            "reference",
            "initiated_by_id",
            "created_at",
        ),
        LOT: (
            "id",
            "fund_pool_id",
            "currency",
            "origin_currency",
            "movement_id",
            "acquired_on",
            "acquired_at",
            "acquired_lot_minor",
            "acquired_origin_basis_minor",
            "acquired_functional_kes_minor",
        ),
    }.items()
]
# (table, constraint, columns)
POOL_KEYS = [
    (TRANSFER, f"{TRANSFER}_source_currency", "source_pool_id, source_currency"),
    (TRANSFER, f"{TRANSFER}_dest_currency", "dest_pool_id, dest_currency"),
    (LOT, f"{LOT}_in_the_pools_currency", "fund_pool_id, currency"),
]

# A product of an amount and a rate passes what a whole-number column holds, hence the wider type throughout.
_CONVERTED = "net_converted_minor::numeric * rate_scaled::numeric"
CONDITIONS = [
    (
        QUOTE,
        "finance_fxquote_far_rate_is_reviewed",
        "needs_approval OR (prior_rate_scaled IS NOT NULL AND "
        "abs(rate_scaled::numeric - prior_rate_scaled::numeric) * 10000 "
        f"<= prior_rate_scaled::numeric * {REVIEWED_BPS})",
    ),
    (
        TRANSFER,
        "finance_fxtransfer_source_adds_up",
        "source_debited_minor::numeric "
        "= net_converted_minor::numeric + source_wire_fee_minor::numeric + intermediary_fee_minor::numeric",
    ),
    (
        TRANSFER,
        "finance_fxtransfer_dest_adds_up",
        "gross_dest_minor::numeric = settled_dest_minor::numeric + dest_receiving_fee_minor::numeric",
    ),
    (
        TRANSFER,
        # Half to even: half up, less one where the exact half met an even number.
        "finance_fxtransfer_converted_at_its_rate",
        f"gross_dest_minor::numeric = div({_CONVERTED} + {SCALE // 2}, {SCALE}) "
        f"- CASE WHEN mod({_CONVERTED}, {2 * SCALE}) = {SCALE // 2} THEN 1 ELSE 0 END",
    ),
]


def _day(column: str) -> str:
    return f"({column} AT TIME ZONE 'Africa/Nairobi')::date"


QUOTE_STARTS = f"""
        PERFORM {_PAIR_LOCK.format(pair="NEW.base_currency || NEW.quote_currency")};
        PERFORM finance_refuse_if(
            NEW.recorded_by_id IS DISTINCT FROM app_actor_id(), 'a rate names the person who recorded it');
        PERFORM finance_refuse_if(NEW.version <> 1 OR NEW.approved_at IS NOT NULL, 'a rate starts unapproved');
        PERFORM finance_refuse_if(
            NEW.effective_date > {_day("NEW.created_at")}, 'a rate is not recorded before its day');
        SELECT q.id, q.rate_scaled, q.effective_date INTO prior FROM {QUOTE} q
        WHERE q.base_currency = NEW.base_currency AND q.quote_currency = NEW.quote_currency
          AND (NOT q.needs_approval OR q.approved_at IS NOT NULL)
        ORDER BY {_LATEST} LIMIT 1;
        SELECT q.rate_scaled INTO reviewed FROM {QUOTE} q
        WHERE q.base_currency = NEW.base_currency AND q.quote_currency = NEW.quote_currency
          AND q.approved_at IS NOT NULL
        ORDER BY {_LATEST} LIMIT 1;
        PERFORM finance_refuse_if(
            (NEW.prior_quote_id, NEW.prior_rate_scaled) IS DISTINCT FROM (prior.id, prior.rate_scaled),
            'a rate is compared with the latest one in use');
        PERFORM finance_refuse_if(
            NEW.needs_approval IS DISTINCT FROM (
                prior.id IS NULL OR NEW.effective_date <= prior.effective_date
                OR abs(NEW.rate_scaled::numeric - prior.rate_scaled::numeric) * 10000
                   > prior.rate_scaled::numeric * {REVIEWED_BPS}
                OR abs(NEW.rate_scaled::numeric - reviewed.rate_scaled::numeric) * 10000
                   > reviewed.rate_scaled::numeric * {REVIEWED_BPS}
            ),
            'a first, distant or replacing rate needs a second person');
"""  # noqa: S608
GUARD_QUOTE = f"""
    IF TG_OP = 'INSERT' THEN
        {QUOTE_STARTS}
    ELSE
        PERFORM finance_refuse_if(OLD.approved_at IS NOT NULL OR NOT OLD.needs_approval, 'a rate in use never changes');
        PERFORM finance_refuse_if(NEW.version <> OLD.version + 1, 'each change counts one version');
        PERFORM finance_refuse_if(
            NEW.approved_by_id IS DISTINCT FROM app_actor_id(), 'an approval names the person who gave it');
    END IF;
"""

_QUOTES_HOLD = f"""
        SELECT count(*) AS usable INTO quoted FROM {QUOTE} q
        WHERE (NOT q.needs_approval OR q.approved_at IS NOT NULL)
          AND {{day}} - q.effective_date BETWEEN 0 AND {QUOTE_AGE_DAYS}
          AND (
              (q.id, q.base_currency, q.quote_currency, q.rate_scaled)
                  = (NEW.rate_quote_id, NEW.source_currency, NEW.dest_currency, NEW.rate_scaled)
              OR (q.id, q.base_currency, q.quote_currency, q.rate_scaled)
                  = (NEW.functional_quote_id, NEW.source_currency, 'KES', NEW.functional_rate_scaled)
          );
        PERFORM finance_refuse_if(
            quoted.usable <> CASE WHEN NEW.functional_quote_id IS NULL THEN 1 ELSE 2 END,
            'a transfer uses rates that are approved and no more than {QUOTE_AGE_DAYS} days old');
"""  # noqa: S608
_RATES_STAND = f"""
        PERFORM finance_refuse_if(
            EXISTS (
                SELECT 1 FROM {QUOTE} used CROSS JOIN LATERAL (
                    SELECT q.rate_scaled FROM {QUOTE} q
                    WHERE (q.base_currency, q.quote_currency, q.effective_date)
                        = (used.base_currency, used.quote_currency, used.effective_date)
                      AND (NOT q.needs_approval OR q.approved_at IS NOT NULL)
                    ORDER BY {_LATEST} LIMIT 1
                ) standing
                WHERE used.id IN (NEW.rate_quote_id, NEW.functional_quote_id)
                  AND standing.rate_scaled <> used.rate_scaled
            ),
            'a transfer is not approved at a rate that was corrected since');
"""  # noqa: S608
GUARD_TRANSFER = f"""
    IF TG_OP = 'INSERT' THEN
        PERFORM finance_refuse_if(
            NEW.initiated_by_id IS DISTINCT FROM app_actor_id(), 'a transfer names the person who started it');
        PERFORM finance_refuse_if(NEW.version <> 1 OR NEW.status <> 'INITIATED', 'a transfer starts unapproved');
        {_QUOTES_HOLD.format(day=_day("NEW.created_at"))}
    ELSE
        PERFORM finance_refuse_if(OLD.status IN ('SETTLED', 'CANCELLED'), 'a finished transfer never changes');
        PERFORM finance_refuse_if(NEW.version <> OLD.version + 1, 'each change counts one version');
        PERFORM finance_refuse_if(
            (OLD.status, NEW.status) NOT IN (
                ('INITIATED', 'APPROVED'), ('INITIATED', 'CANCELLED'),
                ('APPROVED', 'SETTLED'), ('APPROVED', 'CANCELLED')
            ),
            'a transfer is started, then approved, then settled');
        PERFORM finance_refuse_if(
            NEW.status = 'APPROVED' AND NEW.approved_by_id IS DISTINCT FROM app_actor_id(),
            'an approval names the person who gave it');
        PERFORM finance_refuse_if(
            NEW.status <> 'APPROVED'
            AND (NEW.approved_by_id, NEW.approved_at) IS DISTINCT FROM (OLD.approved_by_id, OLD.approved_at),
            'an approval never changes');
        PERFORM finance_refuse_if(
            NEW.status = 'CANCELLED' AND NEW.cancelled_by_id IS DISTINCT FROM app_actor_id(),
            'cancelling names the person who did it');
        IF NEW.status = 'APPROVED' THEN
            {_QUOTES_HOLD.format(day=_day("NEW.approved_at"))}
            {_RATES_STAND}
        END IF;
        IF NEW.status = 'SETTLED' THEN
            PERFORM finance_refuse_if(
                NEW.settled_by_id IS DISTINCT FROM app_actor_id(), 'settling names the person who did it');
            {_QUOTES_HOLD.format(day=_day("NEW.settled_at"))}
        END IF;
    END IF;
"""

GUARD_LOT = f"""
    PERFORM finance_refuse_if(
        (NEW.remaining_lot_minor, NEW.remaining_origin_basis_minor, NEW.remaining_functional_kes_minor)
        IS DISTINCT FROM
        (NEW.acquired_lot_minor, NEW.acquired_origin_basis_minor, NEW.acquired_functional_kes_minor),
        'a lot starts whole');
    IF NEW.movement_id IS NULL THEN
        PERFORM finance_refuse_if(
            NEW.origin_currency <> NEW.currency
            OR EXISTS (SELECT 1 FROM {LOT} l WHERE l.fund_pool_id = NEW.fund_pool_id),
            'only the first lot of a pool stands for money it already held');
    ELSE
        SELECT m.kind, m.fund_pool_id, m.delta_minor, t.source_currency, t.net_converted_minor INTO brought
        FROM {MOVEMENT} m LEFT JOIN {TRANSFER} t ON t.id = m.fx_transfer_id WHERE m.id = NEW.movement_id;
        PERFORM finance_refuse_if(
            (brought.fund_pool_id, brought.delta_minor) IS DISTINCT FROM (NEW.fund_pool_id, NEW.acquired_lot_minor),
            'a lot is what one movement brought into its pool');
        PERFORM finance_refuse_if(
            CASE brought.kind
                WHEN 'POOL_DEPOSIT' THEN NEW.origin_currency = NEW.currency
                WHEN 'FX_TRANSFER_IN' THEN NEW.origin_currency = brought.source_currency
                    AND NEW.acquired_origin_basis_minor <= brought.net_converted_minor
                ELSE false
            END IS NOT TRUE,
            'a lot costs what was paid for it in the currency it came from');
    END IF;
"""  # noqa: S608

QUOTE_GUARD, QUOTE_VARIABLES = "finance_guard_fx_quote", "prior record; reviewed record;"
# (table, function, events, variables, body)
GUARDS = [
    (QUOTE, QUOTE_GUARD, "INSERT OR UPDATE", QUOTE_VARIABLES, GUARD_QUOTE),
    (TRANSFER, "finance_guard_fx_transfer", "INSERT OR UPDATE", "quoted record;", GUARD_TRANSFER),
    (LOT, "finance_guard_fx_lot", "INSERT", "brought record;", GUARD_LOT),
]


def unless(holds: str, constraint: str, rule: str) -> str:
    return f"""
    IF ({holds}) IS NOT TRUE THEN
        RAISE EXCEPTION '{rule}' USING ERRCODE = '23514', CONSTRAINT = '{constraint}';
    END IF;
"""


_SUMS = (
    "COALESCE(sum({0}.lot_minor), 0) AS lot_minor, COALESCE(sum({0}.origin_basis_minor), 0) AS origin_basis_minor, "
    "COALESCE(sum({0}.functional_kes_minor), 0) AS functional_kes_minor"
)
_LOT_ADDS_UP = unless(
    "lot.remaining_lot_minor = lot.acquired_lot_minor - taken.lot_minor + returned.lot_minor "
    "AND lot.remaining_origin_basis_minor "
    "= lot.acquired_origin_basis_minor - taken.origin_basis_minor + returned.origin_basis_minor "
    "AND lot.remaining_functional_kes_minor "
    "= lot.acquired_functional_kes_minor - taken.functional_kes_minor + returned.functional_kes_minor",
    "finance_fxlot_reconciles",
    "a lot holds what it started with, less payments and plus refunds",
)
_REFUND_WITHIN_PAYMENT = unless(
    "returned.lot_minor <= taken.lot_minor AND returned.origin_basis_minor <= taken.origin_basis_minor "
    "AND returned.functional_kes_minor <= taken.functional_kes_minor "
    "AND (returned.lot_minor < taken.lot_minor OR "
    "(returned.origin_basis_minor, returned.functional_kes_minor) "
    "= (taken.origin_basis_minor, taken.functional_kes_minor))",
    "finance_fxrestoration_within_its_payment",
    "refunds put back no more than the payment took, and all of its cost with the last of the money",
)
POOL_HOLDS_ITS_LOTS = unless(
    f"(SELECT p.balance_minor FROM {POOL} p WHERE p.id = target) = "  # noqa: S608
    f"(SELECT COALESCE(sum(l.remaining_lot_minor), 0) FROM {LOT} l "
    "WHERE l.fund_pool_id = target AND l.remaining_lot_minor > 0)",
    "finance_pool_holds_its_lots",
    "a pool holds what is left of its lots",
)
MOVEMENT_IS_TRACED = unless(
    "traced.in_pool AND traced.amount = abs(moved.delta_minor::numeric)",
    "finance_movement_names_its_lots",
    "money that moves in or out of a pool is traced to its lots",
)
RETURNED_TO_LOT = f"""SELECT {_SUMS.format("r")} INTO returned
    FROM {RESTORATION} r JOIN {CONSUMPTION} c ON c.id = r.consumption_id WHERE c.lot_id = target;"""  # noqa: S608


def reconcile_lot(returned: str) -> str:
    """``returned`` adds up what refunds put back into the lot."""
    return f"""
    IF TG_TABLE_NAME = '{LOT}' THEN
        target := NEW.id;
    ELSIF TG_TABLE_NAME = '{CONSUMPTION}' THEN
        target := NEW.lot_id;
    ELSE
        SELECT c.lot_id INTO target FROM {CONSUMPTION} c WHERE c.id = NEW.consumption_id;
    END IF;
    SELECT * INTO lot FROM {LOT} l WHERE l.id = target;
    SELECT {_SUMS.format("c")} INTO taken FROM {CONSUMPTION} c WHERE c.lot_id = target;
    {returned}
    {_LOT_ADDS_UP}
    IF TG_TABLE_NAME = '{RESTORATION}' THEN
        SELECT c.lot_minor, c.origin_basis_minor, c.functional_kes_minor INTO taken
        FROM {CONSUMPTION} c WHERE c.id = NEW.consumption_id;
        SELECT {_SUMS.format("r")} INTO returned FROM {RESTORATION} r WHERE r.consumption_id = NEW.consumption_id;
        {_REFUND_WITHIN_PAYMENT}
    END IF;
"""  # noqa: S608


RECONCILE_POOL_LOTS = f"""
    IF TG_TABLE_NAME = '{POOL}' THEN
        target := NEW.id;
    ELSE
        target := NEW.fund_pool_id;
    END IF;
    {POOL_HOLDS_ITS_LOTS}
"""
_DRAWS_FOLLOW_ON = unless(
    f"NEW.position = 1 OR EXISTS (SELECT 1 FROM {CONSUMPTION} c "  # noqa: S608
    "WHERE c.movement_id = NEW.movement_id AND c.position = NEW.position - 1)",
    "finance_fxconsumption_follows_on",
    "what a payment takes from its lots is numbered from one, with no gaps",
)
# A payment can take from thousands of lots. As its draws are numbered without gaps, only the last one adds them all up.
CHECK_LAST_DRAW = f"""
        SELECT m.fund_pool_id, m.delta_minor INTO moved FROM {MOVEMENT} m WHERE m.id = NEW.movement_id;
        SELECT sum(c.lot_minor) AS amount, bool_and(l.fund_pool_id = moved.fund_pool_id) AS in_pool
        INTO traced FROM {CONSUMPTION} c JOIN {LOT} l ON l.id = c.lot_id WHERE c.movement_id = NEW.movement_id;
        {unless("moved.delta_minor < 0", "finance_movement_names_its_lots", "only a payment takes from lots")}
        {MOVEMENT_IS_TRACED}
        target := moved.fund_pool_id;
        {POOL_HOLDS_ITS_LOTS}
"""  # noqa: S608


def check_draw(once: str) -> str:
    """``once`` runs with the last draw of a payment, when all of them are there."""
    return f"""
    {_DRAWS_FOLLOW_ON}
    IF NOT EXISTS (
        SELECT 1 FROM {CONSUMPTION} c WHERE c.movement_id = NEW.movement_id AND c.position = NEW.position + 1
    ) THEN
        {once}
    END IF;
"""  # noqa: S608


CHECK_MOVEMENT_LOTS = f"""
    IF TG_TABLE_NAME = '{MOVEMENT}' THEN
        target := NEW.id;
    ELSE
        target := NEW.movement_id;
    END IF;
    SELECT m.fund_pool_id, m.delta_minor INTO moved FROM {MOVEMENT} m WHERE m.id = target;
    IF moved.delta_minor < 0 THEN
        SELECT COALESCE(sum(c.lot_minor), 0) AS amount, COALESCE(bool_and(l.fund_pool_id = moved.fund_pool_id), false)
            AS in_pool
        INTO traced FROM {CONSUMPTION} c JOIN {LOT} l ON l.id = c.lot_id WHERE c.movement_id = target;
    ELSE
        SELECT COALESCE(sum(part.amount), 0) AS amount, COALESCE(bool_and(part.pool = moved.fund_pool_id), false)
            AS in_pool
        INTO traced FROM (
            SELECT l.acquired_lot_minor AS amount, l.fund_pool_id AS pool FROM {LOT} l WHERE l.movement_id = target
            UNION ALL
            SELECT r.lot_minor, l.fund_pool_id FROM {RESTORATION} r
            JOIN {CONSUMPTION} c ON c.id = r.consumption_id JOIN {LOT} l ON l.id = c.lot_id
            WHERE r.movement_id = target
        ) part;
    END IF;
    {MOVEMENT_IS_TRACED}
    IF TG_TABLE_NAME = '{RESTORATION}' THEN
        {unless("moved.delta_minor > 0", "finance_movement_names_its_lots", "a refund names the money that came back")}
        target := moved.fund_pool_id;
        {POOL_HOLDS_ITS_LOTS}
    END IF;
"""  # noqa: S608
CHECK_SETTLED = unless(
    "EXISTS (SELECT 1 FROM finance_journalbatch b JOIN finance_fundmovement m ON m.id = b.source_movement_id "
    "WHERE b.id = NEW.journal_batch_id AND b.source_kind = 'FX_CONVERSION' AND m.fx_transfer_id = NEW.id)",
    "finance_fxtransfer_has_its_entry",
    "a settled transfer has moved the money and has its entry in the ledger",
)
CHECK_ENTRY = unless(
    f"EXISTS (SELECT 1 FROM {TRANSFER} t WHERE t.journal_batch_id = NEW.id)",  # noqa: S608
    "finance_exchange_entry_has_its_transfer",
    "an entry for an exchange belongs to a settled transfer",
)
# Both legs of an exchange have one entry, so it is found by what the legs share.
CHECK_LOT_WORTH = unless(
    "NEW.acquired_functional_kes_minor = (SELECT sum(l.functional_debit_minor) FROM finance_journalline l "  # noqa: S608
    "JOIN finance_chartofaccount a ON a.id = l.account_id AND a.is_system_control "
    "JOIN finance_journalbatch b ON b.id = l.batch_id "
    f"JOIN {MOVEMENT} leg ON leg.id = b.source_movement_id "
    f"JOIN {MOVEMENT} brought ON brought.transfer_group_id = leg.transfer_group_id "
    "WHERE brought.id = NEW.movement_id AND l.currency = NEW.currency)",
    "finance_fxlot_worth_its_entry",
    "a lot is worth in shillings what the ledger counted for the same money",
)
RECONCILED_LOT = "finance_reconcile_fx_lot"
RECONCILED_LOT_VARIABLES = f"target uuid; lot {LOT}; taken record; returned record;"
MOVEMENT_LOTS = "finance_check_movement_lots"
DRAW, DRAW_VARIABLES = "finance_check_fx_draw", "target uuid; moved record; traced record;"
# (function, variables, body)
RECONCILERS = [
    (RECONCILED_LOT, RECONCILED_LOT_VARIABLES, reconcile_lot(RETURNED_TO_LOT)),
    ("finance_reconcile_pool_lots", "target uuid;", RECONCILE_POOL_LOTS),
    (MOVEMENT_LOTS, DRAW_VARIABLES, CHECK_MOVEMENT_LOTS),
    (DRAW, DRAW_VARIABLES, check_draw(CHECK_LAST_DRAW)),
    ("finance_check_lot_worth", "", CHECK_LOT_WORTH),
    ("finance_check_fx_settled", "", CHECK_SETTLED),
    ("finance_check_exchange_entry", "", CHECK_ENTRY),
]
# (trigger, table, events, condition, function). Triggers of one table run by name, and the older checks on a pool and
# on a movement come first because they say more precisely what is wrong.
CHECKS = [
    ("finance_fxlot_reconciles", LOT, "INSERT OR UPDATE", "", "finance_reconcile_fx_lot"),
    ("finance_fxconsumption_reconciles", CONSUMPTION, "INSERT", "", "finance_reconcile_fx_lot"),
    ("finance_fxrestoration_reconciles", RESTORATION, "INSERT", "", "finance_reconcile_fx_lot"),
    ("finance_pool_traces_its_lots", POOL, "UPDATE OF balance_minor", "", "finance_reconcile_pool_lots"),
    # A lot changes later only with a draw or a refund. Those check the pool too, but once for each payment and not for
    # each of its lots.
    ("finance_fxlot_traces_its_pool", LOT, "INSERT", "", "finance_reconcile_pool_lots"),
    (
        "finance_movement_traces_its_lots",
        MOVEMENT,
        "INSERT",
        "WHEN (NEW.fund_pool_id IS NOT NULL)",
        MOVEMENT_LOTS,
    ),
    (
        "finance_fxlot_traces_its_movement",
        LOT,
        "INSERT",
        "WHEN (NEW.movement_id IS NOT NULL)",
        MOVEMENT_LOTS,
    ),
    (
        "finance_fxlot_worth_its_entry",
        LOT,
        "INSERT",
        "WHEN (NEW.movement_id IS NOT NULL)",
        "finance_check_lot_worth",
    ),
    ("finance_fxconsumption_traces_its_payment", CONSUMPTION, "INSERT", "", DRAW),
    ("finance_fxrestoration_traces_its_refund", RESTORATION, "INSERT", "", MOVEMENT_LOTS),
    (
        "finance_fxtransfer_settled",
        TRANSFER,
        "UPDATE OF status",
        "WHEN (NEW.status = 'SETTLED')",
        "finance_check_fx_settled",
    ),
    (
        "finance_exchange_entry_reconciles",
        ENTRY,
        "INSERT",
        "WHEN (NEW.source_kind = 'FX_CONVERSION')",
        "finance_check_exchange_entry",
    ),
]

RECONCILE_EXCHANGE = (
    f"""
    IF NEW.fx_transfer_id IS NOT NULL THEN
        SELECT * INTO exchanged FROM {TRANSFER} t WHERE t.id = NEW.fx_transfer_id;
        SELECT count(*) AS legs, count(DISTINCT m.fx_transfer_id) AS transfers, count(DISTINCT m.kind) AS kinds
        INTO moved FROM {MOVEMENT} m WHERE m.transfer_group_id = NEW.transfer_group_id;
"""  # noqa: S608
    + unless(
        "(moved.legs, moved.transfers, moved.kinds) = (2, 1, 2) AND exchanged.status = 'SETTLED' "
        "AND exchanged.settled_by_id = NEW.recorded_by_id AND ("
        "(NEW.kind, NEW.fund_pool_id, NEW.currency, NEW.delta_minor) = ('FX_TRANSFER_OUT', exchanged.source_pool_id, "
        "exchanged.source_currency, -exchanged.source_debited_minor) OR "
        "(NEW.kind, NEW.fund_pool_id, NEW.currency, NEW.delta_minor) = ('FX_TRANSFER_IN', exchanged.dest_pool_id, "
        "exchanged.dest_currency, exchanged.settled_dest_minor))",
        "finance_transfer_group_reconciles",
        "an exchange moves what its transfer says",
    )
    + f"""
    ELSE
        {RECONCILE_GROUP}
    END IF;
"""
)
GROUP_VARIABLES = "moved record; allocated record; withdrawn record; balanced boolean; between_pools boolean;"
EXCHANGE_GROUP_VARIABLES = f"{GROUP_VARIABLES} exchanged {TRANSFER};"

FORWARD_SQL: list[str] = [
    f"ALTER TABLE {LOT} SET (fillfactor = {LOT_FILLFACTOR})",
    *(
        f"ALTER TABLE {table} ADD CONSTRAINT {name} FOREIGN KEY ({columns}) "
        f"REFERENCES {POOL} (id, currency) DEFERRABLE INITIALLY DEFERRED"
        for table, name, columns in POOL_KEYS
    ),
    *(f"ALTER TABLE {table} ADD CONSTRAINT {name} CHECK ({condition})" for table, name, condition in CONDITIONS),
    *(statement for _, name, _, variables, body in GUARDS for statement in guard_sql(name, variables, body)),
    *(
        f"CREATE TRIGGER {name} BEFORE {events} ON {table} FOR EACH ROW EXECUTE FUNCTION {name}()"
        for table, name, events, _, _ in GUARDS
    ),
    *(statement for name, variables, body in RECONCILERS for statement in guard_sql(name, variables, body)),
    *(
        f"CREATE CONSTRAINT TRIGGER {trigger} AFTER {events} ON {table} DEFERRABLE INITIALLY DEFERRED "
        f"FOR EACH ROW {condition} EXECUTE FUNCTION {function}()"
        for trigger, table, events, condition, function in CHECKS
    ),
    *guard_sql(TRANSFER_GROUP, EXCHANGE_GROUP_VARIABLES, RECONCILE_EXCHANGE),
    *(statement for forward, _ in (*FIXED, *APPEND_ONLY, *SECURED) for statement in forward),
]
REVERSE_SQL: list[str] = [
    *(statement for _, reverse in reversed((*FIXED, *APPEND_ONLY, *SECURED)) for statement in reverse),
    *guard_sql(TRANSFER_GROUP, GROUP_VARIABLES, RECONCILE_GROUP),
    *(f"DROP TRIGGER IF EXISTS {trigger} ON {table}" for trigger, table, *_ in CHECKS),
    *(f"DROP FUNCTION IF EXISTS {name}()" for name, _, _ in RECONCILERS),
    *(f"DROP TRIGGER IF EXISTS {name} ON {table}" for table, name, *_ in GUARDS),
    *(f"DROP FUNCTION IF EXISTS {name}()" for _, name, *_ in GUARDS),
    *(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {name}" for table, name, _ in CONDITIONS),
    *(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {name}" for table, name, _ in POOL_KEYS),
    f"ALTER TABLE {LOT} RESET (fillfactor)",
]

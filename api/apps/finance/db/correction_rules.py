"""What turning down a rate, paying out money at its cost and taking a payment back must satisfy, whichever code
writes them.

A refund waits until a second person has confirmed it, and only then moves money.

A payment leaves the bank account at what its lots cost, and a refund enters it at what it puts back into them, so the
bank account and the lots of a pool are always worth the same in shillings.

A database that has been migrated already ran these statements, so changing them takes a migration of its own.
"""

from __future__ import annotations

from apps.finance.db.exchange_rules import (
    CHECK_LAST_DRAW,
    CHECK_MOVEMENT_LOTS,
    CONSUMPTION,
    DRAW,
    DRAW_VARIABLES,
    EXCHANGE_GROUP_VARIABLES,
    GUARD_QUOTE,
    LOT,
    MOVEMENT,
    MOVEMENT_IS_TRACED,
    MOVEMENT_LOTS,
    POOL_HOLDS_ITS_LOTS,
    POOL_VIEW,
    QUOTE_GUARD,
    QUOTE_STARTS,
    QUOTE_VARIABLES,
    RECONCILE_EXCHANGE,
    RECONCILED_LOT,
    RECONCILED_LOT_VARIABLES,
    RESTORATION,
    RETURNED_TO_LOT,
    check_draw,
    reconcile_lot,
    unless,
)
from apps.finance.db.row_access import TRANSFER_GROUP
from apps.platform.db.guards import guard_sql
from apps.platform.db.row_policies import Policy, fixed_columns, holds_org_wide, secure_table

REFUND = "finance_fundpoolrefund"
SECURED_REFUNDS = secure_table(
    REFUND, [Policy("read", "SELECT", holds_org_wide(POOL_VIEW))], system=("SELECT", "INSERT", "UPDATE")
)
FIXED_REFUNDS = fixed_columns(
    REFUND,
    ("id", "fund_pool_id", "payment_id", "amount_minor", "reference", "recorded_by_id", "created_at"),
    even_for_the_system=True,
)
GUARD_REFUND = f"""
    IF TG_OP = 'INSERT' THEN
        PERFORM finance_refuse_if(
            NEW.recorded_by_id IS DISTINCT FROM app_actor_id(), 'a refund names the person who recorded it');
        PERFORM finance_refuse_if(NEW.version <> 1 OR NEW.status <> 'WAITING', 'a refund starts unconfirmed');
        PERFORM finance_refuse_if(
            NOT EXISTS (
                SELECT 1 FROM {MOVEMENT} m WHERE (m.id, m.fund_pool_id) = (NEW.payment_id, NEW.fund_pool_id)
                  AND m.kind IN ('POOL_WITHDRAWAL', 'POOL_ALLOCATION_DEBIT')
            ),
            'a refund belongs to a payment of its pool');
    ELSE
        PERFORM finance_refuse_if(OLD.status <> 'WAITING', 'a refund that was decided never changes');
        PERFORM finance_refuse_if(NEW.version <> OLD.version + 1, 'each change counts one version');
        PERFORM finance_refuse_if(NEW.status = 'WAITING', 'a waiting refund is confirmed or turned down');
        PERFORM finance_refuse_if(
            NEW.status = 'CONFIRMED' AND NEW.confirmed_by_id IS DISTINCT FROM app_actor_id(),
            'a confirmation names the person who gave it');
        PERFORM finance_refuse_if(
            NEW.status = 'REJECTED' AND NEW.rejected_by_id IS DISTINCT FROM app_actor_id(),
            'turning a refund down names the person who did it');
    END IF;
"""  # noqa: S608
_SAME_REFUND = (
    "(m.fund_pool_id, m.refunds_id, m.delta_minor, m.recorded_by_id) "
    "= (r.fund_pool_id, r.payment_id, r.amount_minor, r.confirmed_by_id)"
)
CHECK_CONFIRMED = unless(
    f"EXISTS (SELECT 1 FROM {REFUND} r JOIN {MOVEMENT} m ON m.id = r.movement_id "  # noqa: S608
    f"WHERE r.id = NEW.id AND {_SAME_REFUND})",
    "finance_refund_moved_its_money",
    "a confirmed refund has brought its money back",
)

GUARD_QUOTE_DECIDED = f"""
    IF TG_OP = 'INSERT' THEN
        {QUOTE_STARTS}
        PERFORM finance_refuse_if(NEW.rejected_at IS NOT NULL, 'a rate starts undecided');
    ELSE
        PERFORM finance_refuse_if(OLD.approved_at IS NOT NULL OR NOT OLD.needs_approval, 'a rate in use never changes');
        PERFORM finance_refuse_if(OLD.rejected_at IS NOT NULL, 'a rate that was turned down never changes');
        PERFORM finance_refuse_if(NEW.version <> OLD.version + 1, 'each change counts one version');
        PERFORM finance_refuse_if(
            (NEW.approved_at IS NULL) = (NEW.rejected_at IS NULL), 'a waiting rate is approved or turned down');
        PERFORM finance_refuse_if(
            NEW.approved_at IS NOT NULL AND NEW.approved_by_id IS DISTINCT FROM app_actor_id(),
            'an approval names the person who gave it');
        PERFORM finance_refuse_if(
            NEW.rejected_at IS NOT NULL AND NEW.rejected_by_id IS DISTINCT FROM app_actor_id(),
            'turning a rate down names the person who did it');
    END IF;
"""


def _bank_counts(side: str, parts: str) -> str:
    """The bank line of the entry for this movement against what its lots cost. A line is worth at least one."""
    return unless(
        f"(SELECT sum(l.functional_{side}_minor) FROM finance_journalline l "  # noqa: S608
        "JOIN finance_chartofaccount a ON a.id = l.account_id AND a.is_system_control "
        "JOIN finance_journalbatch b ON b.id = l.batch_id WHERE b.source_movement_id = NEW.movement_id) "
        f"= GREATEST((SELECT sum(p.functional_kes_minor) FROM {parts} p WHERE p.movement_id = NEW.movement_id), 1)",
        "finance_movement_counted_at_cost",
        "money moves in the bank account at what its lots cost",
    )


CHECK_DRAW_AT_COST = check_draw(CHECK_LAST_DRAW + _bank_counts("credit", CONSUMPTION))

# Every lot of a refund asks this. A plain join may read all refunds ever made to answer for one lot, so each draw of
# the lot looks up its own.
RETURNED_TO_EACH_DRAW = f"""SELECT COALESCE(sum(back.lot_minor), 0) AS lot_minor,
           COALESCE(sum(back.origin_basis_minor), 0) AS origin_basis_minor,
           COALESCE(sum(back.functional_kes_minor), 0) AS functional_kes_minor
    INTO returned FROM {CONSUMPTION} c CROSS JOIN LATERAL (
        SELECT sum(r.lot_minor) AS lot_minor, sum(r.origin_basis_minor) AS origin_basis_minor,
               sum(r.functional_kes_minor) AS functional_kes_minor
        FROM {RESTORATION} r WHERE r.consumption_id = c.id
    ) back WHERE c.lot_id = target;"""  # noqa: S608

_REFUND_FOLLOWS_ON = unless(
    f"NEW.position = 1 OR EXISTS (SELECT 1 FROM {RESTORATION} r "  # noqa: S608
    "WHERE r.movement_id = NEW.movement_id AND r.position = NEW.position - 1)",
    "finance_fxrestoration_follows_on",
    "what a refund puts back is numbered from one, with no gaps",
)
# As with payments, only the last part of a refund adds them all up.
CHECK_REFUND = f"""
    {_REFUND_FOLLOWS_ON}
    IF NOT EXISTS (
        SELECT 1 FROM {RESTORATION} r WHERE r.movement_id = NEW.movement_id AND r.position = NEW.position + 1
    ) THEN
        SELECT m.fund_pool_id, m.delta_minor, m.refunds_id INTO moved FROM {MOVEMENT} m WHERE m.id = NEW.movement_id;
        SELECT sum(r.lot_minor) AS amount, bool_and(l.fund_pool_id = moved.fund_pool_id) AS in_pool,
               bool_and(c.movement_id = moved.refunds_id) AS from_its_payment
        INTO traced FROM {RESTORATION} r JOIN {CONSUMPTION} c ON c.id = r.consumption_id JOIN {LOT} l ON l.id = c.lot_id
        WHERE r.movement_id = NEW.movement_id;
        {
    unless(
        "moved.delta_minor > 0 AND traced.from_its_payment",
        "finance_movement_names_its_lots",
        "a refund goes back into the lots its payment took from",
    )
}
        {MOVEMENT_IS_TRACED}
        {_bank_counts("debit", RESTORATION)}
        target := moved.fund_pool_id;
        {POOL_HOLDS_ITS_LOTS}
    END IF;
"""  # noqa: S608

# The trigger on what a refund puts back keeps calling the function it shares with movements and lots, so the table is
# never without its check.
CHECK_MOVEMENT_OR_REFUND = f"""
    IF TG_TABLE_NAME = '{RESTORATION}' THEN
        {CHECK_REFUND}
    ELSE
        {CHECK_MOVEMENT_LOTS}
    END IF;
"""

# A payment that another pool received is not refunded: taking it back would need a leg of that pool as well.
RECONCILE_REFUND = (
    f"""
    IF NEW.refunds_id IS NOT NULL THEN
        SELECT * INTO paid FROM {MOVEMENT} m WHERE m.id = NEW.refunds_id;
        SELECT count(*) AS legs, count(m.refunds_id) AS refunds, sum(m.delta_minor) AS total,
               count(DISTINCT m.kind) AS kinds, count(DISTINCT p.transfer_group_id) AS payments
        INTO moved FROM {MOVEMENT} m LEFT JOIN {MOVEMENT} p ON p.id = m.refunds_id
        WHERE m.transfer_group_id = NEW.transfer_group_id;
"""  # noqa: S608
    + unless(
        "(moved.refunds, moved.kinds, moved.payments) = (moved.legs, moved.legs, 1) "  # noqa: S608
        f"AND moved.legs = (SELECT count(*) FROM {MOVEMENT} p WHERE p.transfer_group_id = paid.transfer_group_id) "
        "AND (moved.legs = 1 OR moved.total = 0) "
        "AND (NEW.kind, paid.kind) IN (('POOL_REFUND', 'POOL_WITHDRAWAL'), ('POOL_REFUND', 'POOL_ALLOCATION_DEBIT'), "
        "('ALLOCATION_REFUND', 'ALLOCATION_DISBURSEMENT')) "
        "AND (NEW.fund_pool_id, NEW.event_id, NEW.allocation_id, NEW.withdrawal_id, NEW.currency) "
        "IS NOT DISTINCT FROM "
        "(paid.fund_pool_id, paid.event_id, paid.allocation_id, paid.withdrawal_id, paid.currency) "
        "AND sign(NEW.delta_minor) = -sign(paid.delta_minor)",
        "finance_transfer_group_reconciles",
        "a refund has the legs of its payment, each the other way round",
    )
    + unless(
        "NEW.fund_pool_id IS NULL OR EXISTS ("  # noqa: S608
        f"SELECT 1 FROM {REFUND} r JOIN {MOVEMENT} m ON m.id = r.movement_id "
        f"WHERE m.id = NEW.id AND r.status = 'CONFIRMED' AND {_SAME_REFUND})",
        "finance_refund_is_confirmed",
        "money comes back once a second person has confirmed it",
    )
    + unless(
        f"(SELECT sum(abs(r.delta_minor)) FROM {MOVEMENT} r WHERE r.refunds_id = paid.id) "  # noqa: S608
        "<= abs(paid.delta_minor)",
        "finance_refunds_within_their_payment",
        "no more comes back than was paid",
    )
    + f"""
    ELSE
        {RECONCILE_EXCHANGE}
    END IF;
"""
)

REFUND_GUARD, CONFIRMED_CHECK = "finance_guard_refund", "finance_check_refund_confirmed"


FORWARD_SQL: list[str] = [
    *guard_sql(REFUND_GUARD, "", GUARD_REFUND),
    f"CREATE TRIGGER {REFUND_GUARD} BEFORE INSERT OR UPDATE ON {REFUND} FOR EACH ROW EXECUTE FUNCTION {REFUND_GUARD}()",
    *guard_sql(CONFIRMED_CHECK, "", CHECK_CONFIRMED),
    f"CREATE CONSTRAINT TRIGGER finance_refund_moved_its_money AFTER UPDATE OF status ON {REFUND} "
    "DEFERRABLE INITIALLY DEFERRED FOR EACH ROW WHEN (NEW.status = 'CONFIRMED') "
    f"EXECUTE FUNCTION {CONFIRMED_CHECK}()",
    *FIXED_REFUNDS[0],
    *SECURED_REFUNDS[0],
    *guard_sql(QUOTE_GUARD, QUOTE_VARIABLES, GUARD_QUOTE_DECIDED),
    *guard_sql(DRAW, DRAW_VARIABLES, CHECK_DRAW_AT_COST),
    *guard_sql(RECONCILED_LOT, RECONCILED_LOT_VARIABLES, reconcile_lot(RETURNED_TO_EACH_DRAW)),
    *guard_sql(MOVEMENT_LOTS, DRAW_VARIABLES, CHECK_MOVEMENT_OR_REFUND),
    *guard_sql(TRANSFER_GROUP, f"{EXCHANGE_GROUP_VARIABLES} paid {MOVEMENT};", RECONCILE_REFUND),
]
REVERSE_SQL: list[str] = [
    *guard_sql(TRANSFER_GROUP, EXCHANGE_GROUP_VARIABLES, RECONCILE_EXCHANGE),
    *guard_sql(MOVEMENT_LOTS, DRAW_VARIABLES, CHECK_MOVEMENT_LOTS),
    *guard_sql(RECONCILED_LOT, RECONCILED_LOT_VARIABLES, reconcile_lot(RETURNED_TO_LOT)),
    *guard_sql(DRAW, DRAW_VARIABLES, check_draw(CHECK_LAST_DRAW)),
    *guard_sql(QUOTE_GUARD, QUOTE_VARIABLES, GUARD_QUOTE),
    *SECURED_REFUNDS[1],
    *FIXED_REFUNDS[1],
    f"DROP TRIGGER finance_refund_moved_its_money ON {REFUND}",
    f"DROP TRIGGER {REFUND_GUARD} ON {REFUND}",
    f"DROP FUNCTION {CONFIRMED_CHECK}()",
    f"DROP FUNCTION {REFUND_GUARD}()",
]

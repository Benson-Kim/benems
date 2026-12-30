"""Who may read the general ledger, and what its rows must satisfy whichever code writes them.

People only read these tables. Every change runs with the server's rights once the person has been authorized, and
the guards below name that person all the same. Treasury staff read everything; a committee's own finance staff read
entries of that committee. An entry sealed for safeguarding is shown only to someone cleared for it.

An entry is checked once all its lines are there. It is written once, so what is wrong is undone by a second entry.

A database that has been migrated already ran these statements, so changing them takes a migration of its own.
"""

from __future__ import annotations

from importlib import import_module

from apps.platform.db.append_only import append_only_sql
from apps.platform.db.guards import guard_sql
from apps.platform.db.row_policies import (
    Policy,
    fixed_columns,
    holds_any,
    restrict_function_sql,
    role_array,
    secure_table,
    through,
)

ACCOUNT = "finance_chartofaccount"
YEAR = "finance_fiscalyear"
PERIOD = "finance_fiscalperiod"
REOPEN = "finance_fiscalperiodreopenapproval"
VOUCHER = "finance_manualjournalvoucher"
VOUCHER_LINE = "finance_manualjournalvoucherline"
BATCH = "finance_journalbatch"
LINE = "finance_journalline"
MOVEMENT = "finance_fundmovement"
RECORD = "finance_financialrecord"
BUDGET_LINE = "finance_eventbudgetline"
SCOPE = "identity_scopenode"

# Fixed copies of the policy's role sets, so an applied migration never changes meaning; tests compare them.
OVERSIGHT = ("Finance officer", "Finance approver", "Leadership coordinator", "US board liaison")
COMMITTEE_STAFF = ("Finance officer", "Finance approver")
# What a period on its way to being closed still takes; a test compares it with the domain's rule.
CLOSING_KINDS = ("MANUAL_VOUCHER", "SAFEGUARDING_VOUCHER", "YEAR_END_CLOSE")
# The account an event record is counted on, which the server chooses; a test compares these too.
INCOME_ACCOUNT = "4190"
OTHER_COSTS_ACCOUNT = "5310"
COST_ACCOUNTS = {
    "ACCOMMODATION": "5210",
    "MATERIALS": "5220",
    "MEALS": "5220",
    "SUPPORT": "5120",
    "TRAVEL": "5210",
    "VENUE": "5220",
}

_DEFINER = "LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp"
# Both answer false to someone who has chosen no grant to work under.
READERS = {
    "finance_has_treasury_oversight()": f"""
    CREATE FUNCTION finance_has_treasury_oversight() RETURNS boolean
    {_DEFINER} AS $$
        SELECT app_active_grant_id() IS NOT NULL AND COALESCE(app_has_org_grant({role_array(OVERSIGHT)}), false)
    $$
    """,
    "finance_can_read_committee_finance(uuid)": f"""
    CREATE FUNCTION finance_can_read_committee_finance(target_committee_id uuid) RETURNS boolean
    {_DEFINER} AS $$
        SELECT app_active_grant_id() IS NOT NULL AND target_committee_id IS NOT NULL
           AND COALESCE(target_committee_id = ANY (app_direct_committee_ids({role_array(COMMITTEE_STAFF)})), false)
    $$
    """,
}

_OVERSEES = "(SELECT finance_has_treasury_oversight())"
_REFERENCE = f"{_OVERSEES} OR {holds_any(COMMITTEE_STAFF)}"
_ENTRY = (
    f"({_OVERSEES} OR finance_can_read_committee_finance(committee_id)) "
    "AND (NOT is_safeguarding_sealed OR (SELECT app_is_safeguarding_cleared()))"
)
_KEPT = ("SELECT", "INSERT", "UPDATE")
SECURED = [
    secure_table(ACCOUNT, [Policy("read", "SELECT", _REFERENCE)], system=_KEPT),
    secure_table(YEAR, [Policy("read", "SELECT", _REFERENCE)], system=_KEPT),
    secure_table(PERIOD, [Policy("read", "SELECT", _REFERENCE)], system=_KEPT),
    secure_table(REOPEN, [Policy("read", "SELECT", _OVERSEES)], system=_KEPT),
    secure_table(VOUCHER, [Policy("read", "SELECT", _ENTRY)], system=_KEPT),
    secure_table(VOUCHER_LINE, [Policy("read", "SELECT", through(VOUCHER, "voucher_id", "true"))]),
    # The server's own work reaches these rows for every command, so the append-only trigger refuses out loud.
    secure_table(BATCH, [Policy("read", "SELECT", _ENTRY)]),
    secure_table(LINE, [Policy("read", "SELECT", through(BATCH, "batch_id", "true"))]),
]
APPEND_ONLY = [append_only_sql(BATCH), append_only_sql(LINE)]
FIXED = [
    fixed_columns(table, columns, even_for_the_system=True)
    for table, columns in {
        ACCOUNT: (
            "id",
            "code",
            "account_type",
            "normal_balance",
            "parent_id",
            "net_asset_class",
            "functional_expense_class",
            "currency_lock",
            "is_system_control",
            "created_at",
        ),
        YEAR: ("id", "name", "starts_on", "ends_on", "created_by_id", "created_at"),
        PERIOD: ("id", "fiscal_year_id", "number", "starts_on", "ends_on", "created_at"),
        REOPEN: ("id", "fiscal_period_id", "reason", "hours", "requested_by_id", "created_at"),
        VOUCHER: ("id", "reverses_batch_id", "prepared_by_id", "created_at"),
    }.items()
]
COMMITTEE_KEYS = [(VOUCHER, f"{VOUCHER}_of_a_committee"), (BATCH, f"{BATCH}_of_a_committee")]

GUARD_ACCOUNT = """
    IF TG_OP = 'INSERT' THEN
        PERFORM finance_refuse_if(NEW.version <> 1, 'a record starts at its first version');
        IF NEW.parent_id IS NOT NULL THEN
            SELECT a.account_type, a.is_posting_allowed INTO parent
            FROM finance_chartofaccount a WHERE a.id = NEW.parent_id FOR SHARE;
            PERFORM finance_refuse_if(
                parent.account_type IS DISTINCT FROM NEW.account_type, 'an account is of the kind its parent is');
            PERFORM finance_refuse_if(parent.is_posting_allowed, 'an account with accounts under it takes no entries');
        END IF;
    ELSE
        PERFORM finance_refuse_if(NEW.version <> OLD.version + 1, 'each change counts one version');
        PERFORM finance_refuse_if(
            NEW.is_posting_allowed AND EXISTS (SELECT 1 FROM finance_chartofaccount a WHERE a.parent_id = NEW.id),
            'an account with accounts under it takes no entries');
    END IF;
"""
# Two years added at one moment cannot see each other, so they take turns.
GUARD_YEAR = """
    PERFORM pg_advisory_xact_lock(hashtextextended('finance:fiscal-years', 0));
    PERFORM finance_refuse_if(NEW.created_by_id IS DISTINCT FROM app_actor_id(), 'a year names who opened it');
    PERFORM finance_refuse_if(
        EXISTS (
            SELECT 1 FROM finance_fiscalyear y
            WHERE y.id <> NEW.id
              AND daterange(y.starts_on, y.ends_on, '[]') && daterange(NEW.starts_on, NEW.ends_on, '[]')
        ),
        'no two fiscal years share a day');
"""
GUARD_PERIOD = """
    IF TG_OP = 'INSERT' THEN
        PERFORM finance_refuse_if(
            NEW.status <> 'OPEN' OR NEW.version <> 1 OR NEW.reopen_expires_at IS NOT NULL, 'a period starts open');
        PERFORM finance_refuse_if(
            NOT EXISTS (
                SELECT 1 FROM finance_fiscalyear y
                WHERE y.id = NEW.fiscal_year_id AND NEW.starts_on >= y.starts_on AND NEW.ends_on <= y.ends_on
            ),
            'a period lies within its year');
        PERFORM finance_refuse_if(
            NEW.number <> 13 AND EXISTS (
                SELECT 1 FROM finance_fiscalperiod p
                WHERE p.id <> NEW.id AND p.number <> 13 AND p.starts_on <= NEW.ends_on AND p.ends_on >= NEW.starts_on
            ),
            'no two months of the calendar share a day');
    ELSE
        PERFORM finance_refuse_if(NEW.version <> OLD.version + 1, 'each change counts one version');
        PERFORM finance_refuse_if(
            (OLD.status, NEW.status) NOT IN (
                ('OPEN', 'SOFT_CLOSE'), ('SOFT_CLOSE', 'SOFT_CLOSE'), ('SOFT_CLOSE', 'HARD_CLOSED'),
                ('SOFT_CLOSE', 'OPEN'), ('HARD_CLOSED', 'OPEN')
            ),
            'a period is closed to daily entries first, and then for good');
        PERFORM finance_refuse_if(
            NEW.status = 'SOFT_CLOSE' AND OLD.status = 'OPEN' AND NEW.soft_closed_by_id IS DISTINCT FROM app_actor_id(),
            'closing names the person who did it');
        PERFORM finance_refuse_if(
            OLD.status = 'SOFT_CLOSE' AND NEW.status = 'SOFT_CLOSE'
            AND NEW.close_requested_by_id IS DISTINCT FROM app_actor_id(),
            'a request names the person who made it');
        PERFORM finance_refuse_if(
            NEW.status = 'HARD_CLOSED' AND (
                NEW.hard_closed_by_id IS DISTINCT FROM app_actor_id()
                OR (NEW.close_requested_by_id, NEW.close_requested_at)
                   IS DISTINCT FROM (OLD.close_requested_by_id, OLD.close_requested_at)
            ),
            'closing for good answers a request and names the person who did it');
        PERFORM finance_refuse_if(
            NEW.status = 'OPEN' AND NOT EXISTS (
                SELECT 1 FROM finance_fiscalperiodreopenapproval a
                WHERE a.fiscal_period_id = NEW.id AND a.approved_by_id = app_actor_id()
                  AND a.expires_at = NEW.reopen_expires_at AND a.created_at >= OLD.soft_closed_at
            ),
            'a closed period opens again only for the time two people agreed');
    END IF;
"""
GUARD_REOPEN = """
    IF TG_OP = 'INSERT' THEN
        PERFORM finance_refuse_if(
            NEW.requested_by_id IS DISTINCT FROM app_actor_id(), 'a request names the person who made it');
        PERFORM finance_refuse_if(NEW.approved_at IS NOT NULL OR NEW.version <> 1, 'a request starts undecided');
    ELSE
        PERFORM finance_refuse_if(OLD.approved_at IS NOT NULL, 'an approval never changes');
        PERFORM finance_refuse_if(NEW.version <> OLD.version + 1, 'each change counts one version');
        PERFORM finance_refuse_if(
            NEW.approved_by_id IS DISTINCT FROM app_actor_id(), 'an approval names the person who gave it');
        PERFORM finance_refuse_if(
            NEW.expires_at IS DISTINCT FROM NEW.approved_at + make_interval(hours => NEW.hours)
            OR NEW.approved_at > statement_timestamp() + interval '5 minutes',
            'a period opens again for the hours that were asked');
    END IF;
"""
# Only its preparer changes a voucher, so whoever approves it has written none of it.
GUARD_VOUCHER = """
    IF TG_OP = 'INSERT' THEN
        PERFORM finance_refuse_if(
            NEW.prepared_by_id IS DISTINCT FROM app_actor_id(), 'a voucher names the person who prepared it');
        PERFORM finance_refuse_if(
            NEW.version <> 1 OR NEW.status <> CASE WHEN NEW.reverses_batch_id IS NULL
                THEN 'DRAFT' ELSE 'PENDING_APPROVAL' END,
            'a voucher starts unapproved');
    ELSE
        PERFORM finance_refuse_if(OLD.status IN ('POSTED', 'CANCELLED'), 'a settled voucher never changes');
        PERFORM finance_refuse_if(NEW.version <> OLD.version + 1, 'each change counts one version');
        PERFORM finance_refuse_if(
            (OLD.status, NEW.status) NOT IN (
                ('DRAFT', 'DRAFT'), ('DRAFT', 'PENDING_APPROVAL'), ('DRAFT', 'CANCELLED'),
                ('PENDING_APPROVAL', 'POSTED'), ('PENDING_APPROVAL', 'CANCELLED')
            ),
            'a voucher is prepared, then submitted, then approved');
        PERFORM finance_refuse_if(
            NEW.status IN ('DRAFT', 'PENDING_APPROVAL') AND NEW.prepared_by_id IS DISTINCT FROM app_actor_id(),
            'only its preparer changes or submits a voucher');
        PERFORM finance_refuse_if(
            (OLD.status, NEW.status) <> ('DRAFT', 'DRAFT')
            AND (NEW.description, NEW.fiscal_period_id, NEW.accounting_date, NEW.committee_id,
                 NEW.is_safeguarding_sealed)
            IS DISTINCT FROM (OLD.description, OLD.fiscal_period_id, OLD.accounting_date, OLD.committee_id,
                              OLD.is_safeguarding_sealed),
            'a submitted voucher stays as it was prepared');
        PERFORM finance_refuse_if(
            NEW.status = 'POSTED' AND NEW.approved_by_id IS DISTINCT FROM app_actor_id(),
            'an approval names the person who gave it');
        PERFORM finance_refuse_if(
            NEW.status = 'CANCELLED' AND NEW.cancelled_by_id IS DISTINCT FROM app_actor_id(),
            'cancelling names the person who did it');
    END IF;
"""
GUARD_VOUCHER_LINE = """
    SELECT v.status, v.prepared_by_id, v.reverses_batch_id INTO voucher
    FROM finance_manualjournalvoucher v
    WHERE v.id = CASE WHEN TG_OP = 'DELETE' THEN OLD.voucher_id ELSE NEW.voucher_id END FOR SHARE;
    PERFORM finance_refuse_if(
        voucher.status IS DISTINCT FROM 'DRAFT' OR voucher.reverses_batch_id IS NOT NULL
        OR voucher.prepared_by_id IS DISTINCT FROM app_actor_id()
        OR (TG_OP = 'UPDATE' AND NEW.voucher_id IS DISTINCT FROM OLD.voucher_id),
        'only its preparer changes the lines of a voucher, and only before submitting it');
    IF TG_OP = 'DELETE' THEN
        PERFORM set_config('app.is_system', caller_system, true);
        RETURN OLD;
    END IF;
"""
# The row lock keeps the period from being closed until this entry is in the ledger.
GUARD_BATCH = f"""
    SELECT p.starts_on, p.ends_on, p.status, p.reopen_expires_at INTO period
    FROM finance_fiscalperiod p WHERE p.id = NEW.fiscal_period_id FOR SHARE;
    PERFORM finance_refuse_if(
        NEW.posted_by_id IS DISTINCT FROM app_actor_id(), 'an entry names the person who posted it');
    PERFORM finance_refuse_if(
        (NEW.accounting_date BETWEEN period.starts_on AND period.ends_on) IS NOT TRUE,
        'an entry is dated within its fiscal period');
    PERFORM finance_refuse_if(period.status = 'HARD_CLOSED', 'a closed fiscal period takes no entries');
    PERFORM finance_refuse_if(
        period.status = 'SOFT_CLOSE' AND NEW.source_kind NOT IN ({", ".join(f"'{kind}'" for kind in CLOSING_KINDS)}),
        'a fiscal period that is being closed takes only the entries that close it');
    PERFORM finance_refuse_if(
        (period.reopen_expires_at IS NULL OR statement_timestamp() <= period.reopen_expires_at) IS NOT TRUE,
        'the time this fiscal period was open again for has run out');
"""  # noqa: S608

# (table, function, events, variables, body)
GUARDS = [
    (ACCOUNT, "finance_guard_account", "INSERT OR UPDATE", "parent record;", GUARD_ACCOUNT),
    (YEAR, "finance_guard_fiscal_year", "INSERT", "", GUARD_YEAR),
    (PERIOD, "finance_guard_fiscal_period", "INSERT OR UPDATE", "", GUARD_PERIOD),
    (REOPEN, "finance_guard_period_reopen", "INSERT OR UPDATE", "", GUARD_REOPEN),
    (VOUCHER, "finance_guard_voucher", "INSERT OR UPDATE", "", GUARD_VOUCHER),
    (VOUCHER_LINE, "finance_guard_voucher_line", "INSERT OR UPDATE OR DELETE", "voucher record;", GUARD_VOUCHER_LINE),
    (BATCH, "finance_guard_journal_batch_insert", "INSERT", "period record;", GUARD_BATCH),
]


def _unless(holds: str, constraint: str, rule: str) -> str:
    return f"""
    IF ({holds}) IS NOT TRUE THEN
        RAISE EXCEPTION '{rule}' USING ERRCODE = '23514', CONSTRAINT = '{constraint}';
    END IF;
"""


_SIDES = "debit_minor, {0}.credit_minor, {0}.functional_debit_minor, {0}.functional_credit_minor"
_SWAPPED = "credit_minor, {0}.debit_minor, {0}.functional_credit_minor, {0}.functional_debit_minor"
RECONCILE_BATCH = "".join(
    [
        """
    IF TG_TABLE_NAME = 'finance_journalbatch' THEN
        entry_id := NEW.id;
    ELSE
        entry_id := NEW.batch_id;
    END IF;
    SELECT * INTO entry FROM finance_journalbatch b WHERE b.id = entry_id;
    SELECT count(*) AS lines, sum(l.functional_debit_minor) AS debits, sum(l.functional_credit_minor) AS credits,
           bool_and(a.is_posting_allowed) AS allowed,
           bool_and(a.currency_lock = '' OR a.currency_lock = l.currency) AS in_currency,
           bool_or(a.is_system_control) AS on_control
    INTO posted FROM finance_journalline l JOIN finance_chartofaccount a ON a.id = l.account_id
    WHERE l.batch_id = entry_id;
""",
        _unless(
            "posted.lines >= 2 AND posted.lines = entry.line_count",
            "finance_batch_lines_complete",
            "an entry has at least two lines, and all of them from the start",
        ),
        _unless(
            "posted.debits > 0 AND posted.debits = posted.credits AND NOT EXISTS ("
            "SELECT 1 FROM finance_journalline l WHERE l.batch_id = entry_id "
            "GROUP BY l.currency HAVING sum(l.debit_minor) <> sum(l.credit_minor))",
            "finance_batch_balances",
            "the debits and credits of an entry are equal",
        ),
        _unless("posted.allowed", "finance_batch_accounts_take_entries", "an account of this entry takes no entries"),
        _unless("posted.in_currency", "finance_batch_accounts_in_currency", "an account holds one currency only"),
        _unless(
            "entry.source_movement_id IS NOT NULL OR NOT posted.on_control",
            "finance_batch_bank_follows_pools",
            "a bank account of the fund pools changes only when money of a pool moves",
        ),
        """
    IF entry.reverses_batch_id IS NOT NULL THEN
        SELECT * INTO original FROM finance_journalbatch b WHERE b.id = entry.reverses_batch_id;
""",
        _unless(
            "original.reverses_batch_id IS NULL AND original.source_movement_id IS NULL "
            "AND (original.source_kind = 'EVENT_RECORD') = (entry.voucher_id IS NULL) "
            "AND (original.committee_id, original.is_safeguarding_sealed) "
            "IS NOT DISTINCT FROM (entry.committee_id, entry.is_safeguarding_sealed)",
            "finance_batch_may_be_reversed",
            "this entry is undone where it came from, or by two people",
        ),
        _unless(
            "NOT EXISTS (SELECT 1 FROM "  # noqa: S608
            "(SELECT * FROM finance_journalline WHERE batch_id = entry_id) mine FULL JOIN "
            "(SELECT * FROM finance_journalline WHERE batch_id = entry.reverses_batch_id) theirs USING (position) "
            f"WHERE (mine.account_id, mine.currency, mine.fx_rate_scaled, mine.{_SIDES.format('mine')}) "
            "IS DISTINCT FROM "
            f"(theirs.account_id, theirs.currency, theirs.fx_rate_scaled, theirs.{_SWAPPED.format('theirs')}))",
            "finance_batch_mirrors_its_original",
            "a reversal swaps the lines of its entry and nothing else",
        ),
        """
    END IF;
    IF entry.voucher_id IS NOT NULL THEN
        SELECT * INTO voucher FROM finance_manualjournalvoucher v WHERE v.id = entry.voucher_id;
""",
        _unless(
            "(voucher.status, voucher.approved_by_id, voucher.reverses_batch_id, "
            "voucher.committee_id, voucher.is_safeguarding_sealed) IS NOT DISTINCT FROM "
            "('POSTED', entry.posted_by_id, entry.reverses_batch_id, entry.committee_id, "
            "entry.is_safeguarding_sealed)",
            "finance_batch_follows_its_voucher",
            "a manual entry is what another person approved",
        ),
        """
        IF voucher.reverses_batch_id IS NULL THEN
""",
        _unless(
            "(voucher.fiscal_period_id, voucher.accounting_date) IS NOT DISTINCT FROM "
            "(entry.fiscal_period_id, entry.accounting_date) AND NOT EXISTS (SELECT 1 FROM "
            "(SELECT * FROM finance_journalline WHERE batch_id = entry_id) mine FULL JOIN "
            "(SELECT * FROM finance_manualjournalvoucherline WHERE voucher_id = entry.voucher_id) theirs "
            "USING (position) WHERE (mine.account_id, mine.currency, mine.debit_minor, mine.credit_minor) "
            "IS DISTINCT FROM (theirs.account_id, theirs.currency, theirs.debit_minor, theirs.credit_minor))",
            "finance_batch_follows_its_voucher",
            "a manual entry has the lines another person approved",
        ),
        """
        END IF;
    END IF;
    IF entry.source_movement_id IS NOT NULL THEN
""",
        # Each leg can be named once, so naming one certain leg leaves room for one entry in all.
        _unless(
            "EXISTS (SELECT 1 FROM finance_fundmovement s WHERE s.id = entry.source_movement_id "
            "AND s.fund_pool_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM finance_fundmovement o "
            "WHERE o.transfer_group_id = s.transfer_group_id AND o.fund_pool_id IS NOT NULL "
            "AND o.delta_minor < s.delta_minor))",
            "finance_batch_names_the_paying_pool",
            "a movement has one entry, which names the leg of the pool that paid, or of the only pool",
        ),
        # By currency, so a transfer between two pools and an exchange follow the same rule as a deposit.
        _unless(
            "NOT EXISTS (SELECT 1 FROM "
            "(SELECT l.currency, sum(l.debit_minor - l.credit_minor) AS amount FROM finance_journalline l "
            "JOIN finance_chartofaccount a ON a.id = l.account_id AND a.is_system_control "
            "WHERE l.batch_id = entry_id GROUP BY l.currency) booked FULL JOIN "
            "(SELECT m.currency, sum(m.delta_minor) AS amount FROM finance_fundmovement m "
            "WHERE m.fund_pool_id IS NOT NULL AND m.transfer_group_id = "
            "(SELECT s.transfer_group_id FROM finance_fundmovement s WHERE s.id = entry.source_movement_id) "
            "GROUP BY m.currency) moved USING (currency) "
            "WHERE COALESCE(booked.amount, 0) <> COALESCE(moved.amount, 0))",
            "finance_batch_matches_its_movement",
            "the bank accounts change by what the fund pools do",
        ),
        """
    END IF;
    SELECT b.source_financial_record_id INTO record_id FROM finance_journalbatch b
    WHERE b.id IN (entry.id, entry.origin_batch_id, original.id, original.origin_batch_id)
      AND b.source_financial_record_id IS NOT NULL;
""",
        _unless(
            "record_id IS NOT NULL OR 'EVENT_RECORD' NOT IN (entry.source_kind, COALESCE(original.source_kind, ''))",
            "finance_batch_follows_its_record",
            "an entry for an event record names that record, or the first entry made for it",
        ),
        """
    IF record_id IS NOT NULL THEN
""",
        _unless(
            "finance_record_is_posted(record_id)",
            "finance_record_has_its_entry",
            "an active event record has exactly one entry that stands, for its amount and on its account",
        ),
        """
    END IF;
""",
    ]
)

# The caller must be able to read every table named here, so only the triggers below call it.
_COST_ACCOUNT = " ".join(f"WHEN '{category}' THEN '{code}'" for category, code in COST_ACCOUNTS.items())
RECORD_IS_POSTED = f"""
    CREATE FUNCTION finance_record_is_posted(target_record_id uuid) RETURNS boolean
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
        WITH initial AS MATERIALIZED (
            SELECT b.id FROM finance_journalbatch b WHERE b.source_financial_record_id = target_record_id
        ), standing AS (
            SELECT b.id FROM finance_journalbatch b
            WHERE (b.id = (SELECT i.id FROM initial i) OR b.origin_batch_id = (SELECT i.id FROM initial i))
              AND NOT EXISTS (SELECT 1 FROM finance_journalbatch undone WHERE undone.reverses_batch_id = b.id)
        )
        SELECT CASE WHEN r.archived_at IS NOT NULL THEN NOT EXISTS (SELECT 1 FROM standing)
        ELSE (SELECT count(*) FROM standing) = 1 AND EXISTS (
            SELECT 1 FROM standing s JOIN finance_journalline l ON l.batch_id = s.id
            JOIN finance_chartofaccount a ON a.id = l.account_id
            WHERE l.currency = r.currency
              AND CASE WHEN r.kind = 'INCOME'
                  THEN a.code = '{INCOME_ACCOUNT}' AND l.credit_minor = r.amount_minor
                  ELSE a.code = CASE charged.category {_COST_ACCOUNT} ELSE '{OTHER_COSTS_ACCOUNT}' END
                      AND l.debit_minor = r.amount_minor END
        ) END
        FROM finance_financialrecord r LEFT JOIN finance_eventbudgetline charged ON charged.id = r.budget_line_id
        WHERE r.id = target_record_id
    $$
"""  # noqa: S608
CHECK_RECORD = _unless(
    "finance_record_is_posted(NEW.id)",
    "finance_record_has_its_entry",
    "an active event record has exactly one entry that stands, for its amount and on its account",
)
CHECK_BUDGET_LINE = _unless(
    "NOT EXISTS (SELECT 1 FROM finance_financialrecord r WHERE r.budget_line_id = NEW.id "
    "AND r.archived_at IS NULL AND NOT finance_record_is_posted(r.id))",
    "finance_budgetline_payments_follow_it",
    "what was paid under a budget line is counted on the account of its category",
)
CHECK_MOVEMENT = _unless(
    "EXISTS (SELECT 1 FROM finance_journalbatch b JOIN finance_fundmovement m ON m.id = b.source_movement_id "
    "WHERE m.transfer_group_id = NEW.transfer_group_id)",
    "finance_movement_has_its_entry",
    "money that moved has its entry in the ledger",
)
CHECK_VOUCHER = _unless(
    "EXISTS (SELECT 1 FROM finance_journalbatch b WHERE b.voucher_id = NEW.id)",
    "finance_voucher_has_its_entry",
    "an approved voucher has its entry in the ledger",
)
# (function, variables, body)
RECONCILERS = [
    (
        "finance_reconcile_journal_batch",
        "entry_id uuid; record_id uuid; entry finance_journalbatch; original finance_journalbatch; "
        "voucher finance_manualjournalvoucher; posted record;",
        RECONCILE_BATCH,
    ),
    ("finance_check_record_posted", "", CHECK_RECORD),
    ("finance_check_budget_line_posted", "", CHECK_BUDGET_LINE),
    ("finance_check_movement_posted", "", CHECK_MOVEMENT),
    ("finance_check_voucher_posted", "", CHECK_VOUCHER),
]
_AT_ONCE, _AT_COMMIT = "INITIALLY IMMEDIATE", "INITIALLY DEFERRED"
# (trigger, table, events, condition, timing, function). Triggers of one table run by name, and the pools' own checks
# on a movement come first because they say more precisely what is wrong.
CHECKS = [
    ("finance_batch_reconciles", BATCH, "INSERT", "", _AT_ONCE, "finance_reconcile_journal_batch"),
    ("finance_line_reconciles", LINE, "INSERT", "", _AT_ONCE, "finance_reconcile_journal_batch"),
    ("finance_movement_reconciles_posting", MOVEMENT, "INSERT", "", _AT_COMMIT, "finance_check_movement_posted"),
    (
        "finance_record_reconciles_posting",
        RECORD,
        "INSERT OR UPDATE OF kind, currency, amount_minor, budget_line_id, archived_at",
        "",
        _AT_COMMIT,
        "finance_check_record_posted",
    ),
    (
        "finance_budgetline_reconciles_posting",
        BUDGET_LINE,
        "UPDATE OF category",
        "WHEN (NEW.category IS DISTINCT FROM OLD.category)",
        _AT_COMMIT,
        "finance_check_budget_line_posted",
    ),
    (
        "finance_voucher_reconciles_posting",
        VOUCHER,
        "UPDATE OF status",
        "WHEN (NEW.status = 'POSTED')",
        _AT_COMMIT,
        "finance_check_voucher_posted",
    ),
]

# Money that leaves one pool for another is a paid withdrawal and a deposit under one transfer.
RECONCILE_GROUP = """
    SELECT count(*) AS legs, sum(m.delta_minor) AS total, count(DISTINCT m.currency) AS currencies,
           count(DISTINCT m.allocation_id) AS allocations, count(DISTINCT m.fund_pool_id) AS pools,
           count(*) FILTER (WHERE m.kind = 'POOL_ALLOCATION_DEBIT') AS debits,
           count(*) FILTER (WHERE m.kind = 'ALLOCATION_DISBURSEMENT') AS payments,
           count(*) FILTER (WHERE m.kind = 'POOL_WITHDRAWAL') AS withdrawals,
           count(*) FILTER (WHERE m.kind = 'POOL_DEPOSIT') AS deposits
    INTO moved FROM finance_fundmovement m WHERE m.transfer_group_id = NEW.transfer_group_id;
    between_pools := (moved.legs, moved.total, moved.currencies, moved.pools, moved.withdrawals, moved.deposits)
        IS NOT DISTINCT FROM (2, 0, 1, 2, 1, 1);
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
        balanced := (moved.legs = 1 OR between_pools)
            AND (withdrawn.status, withdrawn.amount_minor, withdrawn.currency, withdrawn.fund_pool_id,
                 withdrawn.executed_by_id)
                IS NOT DISTINCT FROM ('EXECUTED', -NEW.delta_minor, NEW.currency, NEW.fund_pool_id,
                                      NEW.recorded_by_id);
    ELSE
        balanced := moved.legs = 1 OR between_pools;
    END IF;
    IF balanced IS NOT TRUE THEN
        RAISE EXCEPTION 'the legs of a movement belong together and add up'
            USING ERRCODE = '23514', CONSTRAINT = 'finance_transfer_group_reconciles';
    END IF;
"""
TRANSFER_GROUP = "finance_reconcile_transfer_group"
_TRANSFER_VARIABLES = "moved record; allocated record; withdrawn record; balanced boolean; between_pools boolean;"
_EARLIER = import_module("apps.finance.migrations.0002_finance_rules")
_EARLIER_GROUP = next(item for item in _EARLIER.RECONCILERS if item[0] == TRANSFER_GROUP)

FORWARD_SQL: list[str] = [
    *READERS.values(),
    *(statement for signature in READERS for statement in restrict_function_sql(signature, BATCH)),
    *(
        f"ALTER TABLE {table} ADD CONSTRAINT {name} FOREIGN KEY (committee_id, committee_scope_kind) "
        f"REFERENCES {SCOPE} (id, kind) DEFERRABLE INITIALLY DEFERRED"
        for table, name in COMMITTEE_KEYS
    ),
    *(statement for _, name, _, variables, body in GUARDS for statement in guard_sql(name, variables, body)),
    *(
        f"CREATE TRIGGER {name} BEFORE {events} ON {table} FOR EACH ROW EXECUTE FUNCTION {name}()"
        for table, name, events, _, _ in GUARDS
    ),
    RECORD_IS_POSTED,
    "REVOKE ALL ON FUNCTION finance_record_is_posted(uuid) FROM PUBLIC",
    *(statement for name, variables, body in RECONCILERS for statement in guard_sql(name, variables, body)),
    *(
        f"CREATE CONSTRAINT TRIGGER {trigger} AFTER {events} ON {table} DEFERRABLE {timing} "
        f"FOR EACH ROW {condition} EXECUTE FUNCTION {function}()"
        for trigger, table, events, condition, timing, function in CHECKS
    ),
    *guard_sql(TRANSFER_GROUP, _TRANSFER_VARIABLES, RECONCILE_GROUP),
    *(statement for forward, _ in (*FIXED, *APPEND_ONLY, *SECURED) for statement in forward),
]
REVERSE_SQL: list[str] = [
    *(statement for _, reverse in reversed((*FIXED, *APPEND_ONLY, *SECURED)) for statement in reverse),
    *guard_sql(TRANSFER_GROUP, _EARLIER_GROUP[1], _EARLIER_GROUP[2]),
    *(f"DROP TRIGGER IF EXISTS {trigger} ON {table}" for trigger, table, *_ in CHECKS),
    *(f"DROP FUNCTION IF EXISTS {name}()" for name, _, _ in RECONCILERS),
    "DROP FUNCTION IF EXISTS finance_record_is_posted(uuid)",
    *(f"DROP TRIGGER IF EXISTS {name} ON {table}" for table, name, *_ in GUARDS),
    *(f"DROP FUNCTION IF EXISTS {name}()" for _, name, *_ in GUARDS),
    *(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {name}" for table, name in COMMITTEE_KEYS),
    *(f"DROP FUNCTION IF EXISTS {signature}" for signature in READERS),
]

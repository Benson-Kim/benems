"""What finance keeps when a person is erased.

An allocation to a student names them by id alone, and its words are sealed under their own key, which their
erasure destroys. The amounts, dates and the ledger stay: accounts must still add up. Budgets and payments are
accounting evidence and describe purchases, so forms ask for a supplier and never for a student.
"""

from __future__ import annotations

from apps.beneficiaries.personal_data import SEALED, named_by_id_alone
from apps.finance.models import MissionAllocation
from apps.platform.services.personal_data import PersonalData, registry

_POOL = "Describes money the organization holds, not a person"
_EVIDENCE = "Accounting evidence of what was bought or received, kept as long as the accounts are"
_CODES = "Holds codes and identifiers only"
_ACCOUNTS = "Fixes when and for what the accounts count it"
_BUDGET = "Says what a committee may spend and why, never on whom: forms ask for a purpose and not for a person"
_CHART = "Names an account of the general ledger, not a person"
_CALENDAR = "The organization's own calendar of accounts"
_RATE = "Says what a currency is worth and who published it, not a person"
_LOT = "Fixes the order in which a pool's money is spent"
_ENTRY = "Says what an entry in the accounts is for. Forms ask for the matter and never for a student"

named_by_id_alone(MissionAllocation)
registry.declare(
    PersonalData(
        "finance.FundPool",
        keep={
            "code": _CODES,
            "name": _POOL,
            "archive_reason": _POOL,
            "allowed_committee_ids": _CODES,
            "allowed_categories": _CODES,
            "available_from": _POOL,
            "restriction_expires_on": _POOL,
        },
    ),
    PersonalData(
        "finance.FundPoolWithdrawal",
        keep={"purpose": _EVIDENCE, "reference": _CODES, "decision_note": _EVIDENCE},
    ),
    PersonalData(
        "finance.EventBudgetLine",
        keep={"event_scope_kind": _CODES, "description": _EVIDENCE, "archive_reason": _EVIDENCE},
    ),
    PersonalData(
        "finance.FinancialRecord",
        keep={
            "event_scope_kind": _CODES,
            "description": _EVIDENCE,
            "counterparty": _EVIDENCE,
            "reference": _CODES,
            "occurred_on": _ACCOUNTS,
            "archive_reason": _EVIDENCE,
        },
    ),
    PersonalData(
        "finance.MissionAllocation",
        keep={
            "event_scope_kind": _CODES,
            "need_label": "Names a need shared by many people, never one of them",
            "description": SEALED,
            "withdrawal_reason": SEALED,
            "archive_reason": SEALED,
            "disbursement_reference": _CODES,
        },
    ),
    PersonalData("finance.Budget", keep={"title": _BUDGET, "starts_on": _ACCOUNTS, "ends_on": _ACCOUNTS}),
    PersonalData("finance.BudgetLine", keep={"description": _BUDGET}),
    PersonalData("finance.BudgetVarianceOverrideApproval", keep={"reason": _BUDGET}),
    PersonalData("finance.BudgetVirement", keep={"reason": _BUDGET}),
    PersonalData("finance.BudgetEncumbrance", keep={"description": _BUDGET}),
    PersonalData("finance.EncumbranceEvent", keep={"reason": _BUDGET}),
    PersonalData("finance.FundMovement", keep={"event_scope_kind": _CODES, "reference": _CODES}),
    PersonalData("finance.ChartOfAccount", keep={"code": _CODES, "name": _CHART}),
    PersonalData("finance.FiscalYear", keep={"name": _CALENDAR, "starts_on": _CALENDAR, "ends_on": _CALENDAR}),
    PersonalData("finance.FiscalPeriod", keep={"starts_on": _CALENDAR, "ends_on": _CALENDAR}),
    PersonalData("finance.FiscalPeriodReopenApproval", keep={"reason": _ENTRY}),
    PersonalData(
        "finance.ManualJournalVoucher",
        keep={
            "committee_scope_kind": _CODES,
            "description": _ENTRY,
            "accounting_date": _ACCOUNTS,
            "cancel_reason": _ENTRY,
        },
    ),
    PersonalData(
        "finance.JournalBatch",
        keep={"committee_scope_kind": _CODES, "description": _ENTRY, "accounting_date": _ACCOUNTS},
    ),
    PersonalData("finance.FXRateQuote", keep={"effective_date": _RATE, "quote_source": _RATE}),
    PersonalData("finance.FXConversionTransfer", keep={"reference": _CODES, "cancel_reason": _ENTRY}),
    PersonalData("finance.FXLot", keep={"acquired_on": _LOT}),
)

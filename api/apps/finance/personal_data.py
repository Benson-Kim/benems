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
)

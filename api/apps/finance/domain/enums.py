from __future__ import annotations

from enum import StrEnum


class BudgetCategory(StrEnum):
    TRAVEL = "TRAVEL"
    ACCOMMODATION = "ACCOMMODATION"
    MEALS = "MEALS"
    VENUE = "VENUE"
    MATERIALS = "MATERIALS"
    SUPPORT = "SUPPORT"
    OTHER = "OTHER"


class RecordKind(StrEnum):
    EXPENSE = "EXPENSE"
    INCOME = "INCOME"


class RecipientKind(StrEnum):
    BENEFICIARY = "BENEFICIARY"
    SCHOOL = "SCHOOL"
    NEED = "NEED"


class SupportKind(StrEnum):
    SCHOLARSHIP = "SCHOLARSHIP"
    SUPPORT = "SUPPORT"


class AllocationStatus(StrEnum):
    DRAFT = "DRAFT"
    APPROVED = "APPROVED"
    DISBURSED = "DISBURSED"


class WithdrawalStatus(StrEnum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    EXECUTED = "EXECUTED"
    CANCELLED = "CANCELLED"


class MovementKind(StrEnum):
    POOL_DEPOSIT = "POOL_DEPOSIT"
    POOL_WITHDRAWAL = "POOL_WITHDRAWAL"
    POOL_ALLOCATION_DEBIT = "POOL_ALLOCATION_DEBIT"
    ALLOCATION_DISBURSEMENT = "ALLOCATION_DISBURSEMENT"
    FX_TRANSFER_OUT = "FX_TRANSFER_OUT"
    FX_TRANSFER_IN = "FX_TRANSFER_IN"


class FxTransferStatus(StrEnum):
    INITIATED = "INITIATED"
    APPROVED = "APPROVED"
    SETTLED = "SETTLED"
    CANCELLED = "CANCELLED"

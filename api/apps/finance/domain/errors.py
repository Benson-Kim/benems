"""Refusals that a screen needs to tell apart from other conflicts."""

from __future__ import annotations

from apps.platform.domain.errors import ConflictError


class InsufficientFundsError(ConflictError):
    code = "insufficient_funds"
    default_message = "This fund pool does not hold enough for that amount."


class InvalidTransitionError(ConflictError):
    code = "invalid_transition"
    default_message = "This record cannot take that step now."


class CurrencyMismatchError(ConflictError):
    code = "currency_mismatch"
    default_message = "The budget line is in another currency."


class DuplicateReferenceError(ConflictError):
    code = "duplicate_reference"
    default_message = "This reference is already recorded on this event."


class DuplicateAllocationError(ConflictError):
    code = "duplicate_allocation"
    default_message = "This student already has this kind of allocation on this event. Change that one instead."


class ReceiptInUseError(ConflictError):
    code = "receipt_in_use"
    default_message = "This receipt already belongs to another record."


class RecipientNotEligibleError(ConflictError):
    code = "recipient_not_eligible"
    default_message = "Only a current college student can be named on an allocation."


class BudgetExceededError(ConflictError):
    code = "budget_exceeded"
    default_message = "This would pass the ceiling of the budget line."


class PoolRestrictionError(ConflictError):
    code = "pool_restriction"
    default_message = "The conditions on this money do not allow this use."


class MotionAlreadyUsedError(ConflictError):
    code = "motion_already_used"
    default_message = "This motion has already been used for another decision. Each needs a motion of its own."

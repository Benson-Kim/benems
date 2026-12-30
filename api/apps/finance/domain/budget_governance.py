"""What a committee may promise, move and spend: ceilings, reservations, virements and restricted money.

Amounts are whole minor units and shares are basis points, so no rule here rounds. The browser runs the same
arithmetic to show a consequence before it happens; the database checks it again when it does.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from apps.finance.domain.enums import BudgetCategory
from apps.finance.domain.errors import (
    BudgetExceededError,
    InvalidTransitionError,
    PoolRestrictionError,
)
from apps.finance.domain.rules import MAX_MINOR
from apps.platform.domain.errors import ConflictError, ValidationError

BPS = 10_000
MAX_VARIANCE_BPS = 1_500
MAX_MINOR_VIREMENT_BPS = 1_000
MAX_BUDGET_LINES = 200
MAX_TITLE = 200


class BudgetHierarchyLevel(StrEnum):
    ORGANIZATION_MASTER = "ORGANIZATION_MASTER"
    COMMITTEE = "COMMITTEE"
    PROGRAMME_CYCLE = "PROGRAMME_CYCLE"
    EVENT = "EVENT"
    SCHOOL = "SCHOOL"


class BudgetStatus(StrEnum):
    DRAFT = "DRAFT"
    PENDING_RATIFICATION = "PENDING_RATIFICATION"
    ACTIVE = "ACTIVE"
    FROZEN = "FROZEN"
    CLOSED = "CLOSED"


class EncumbranceSourceType(StrEnum):
    PURCHASE_COMMITMENT = "PURCHASE_COMMITMENT"
    MISSION_ALLOCATION = "MISSION_ALLOCATION"
    SCHOLARSHIP_AWARD = "SCHOLARSHIP_AWARD"
    IMPREST_ADVANCE = "IMPREST_ADVANCE"
    SAFEGUARDING_CASE = "SAFEGUARDING_CASE"


class EncumbranceEventKind(StrEnum):
    RESERVED = "RESERVED"
    RELEASED = "RELEASED"
    DISBURSED = "DISBURSED"


class VirementTier(StrEnum):
    INTRA_MINOR = "INTRA_MINOR"
    INTRA_MAJOR = "INTRA_MAJOR"
    CROSS_COMMITTEE = "CROSS_COMMITTEE"


class VirementStatus(StrEnum):
    PROPOSED = "PROPOSED"
    SOURCE_APPROVED = "SOURCE_APPROVED"
    EXECUTED = "EXECUTED"


class OverrideStatus(StrEnum):
    REQUESTED = "REQUESTED"
    APPROVED = "APPROVED"


class RestrictionKind(StrEnum):
    UNRESTRICTED = "UNRESTRICTED"
    BOARD_DESIGNATED = "BOARD_DESIGNATED"
    DONOR_RESTRICTED_PURPOSE = "DONOR_RESTRICTED_PURPOSE"
    DONOR_RESTRICTED_TIME = "DONOR_RESTRICTED_TIME"


# Levels that are about one record elsewhere, which the budget has to name.
NAMES_A_SUBJECT = frozenset(
    {BudgetHierarchyLevel.PROGRAMME_CYCLE, BudgetHierarchyLevel.EVENT, BudgetHierarchyLevel.SCHOOL}
)
_DEPTH: Mapping[BudgetHierarchyLevel, int] = {
    BudgetHierarchyLevel.ORGANIZATION_MASTER: 0,
    BudgetHierarchyLevel.COMMITTEE: 1,
    BudgetHierarchyLevel.PROGRAMME_CYCLE: 2,
    BudgetHierarchyLevel.EVENT: 3,
    BudgetHierarchyLevel.SCHOOL: 3,
}
_BUDGET_STEPS: Mapping[BudgetStatus, frozenset[BudgetStatus]] = {
    BudgetStatus.DRAFT: frozenset({BudgetStatus.PENDING_RATIFICATION}),
    BudgetStatus.PENDING_RATIFICATION: frozenset({BudgetStatus.DRAFT, BudgetStatus.ACTIVE}),
    BudgetStatus.ACTIVE: frozenset({BudgetStatus.FROZEN, BudgetStatus.CLOSED}),
    BudgetStatus.FROZEN: frozenset({BudgetStatus.ACTIVE, BudgetStatus.CLOSED}),
    BudgetStatus.CLOSED: frozenset(),
}


def move_budget(status: BudgetStatus, target: BudgetStatus) -> BudgetStatus:
    if target in _BUDGET_STEPS[status]:
        return target
    raise InvalidTransitionError(f"This budget is {status.replace('_', ' ').lower()}, so it cannot take that step.")


def check_parent(level: BudgetHierarchyLevel, parent: BudgetHierarchyLevel) -> None:
    if _DEPTH[parent] >= _DEPTH[level]:
        raise ValidationError("A budget belongs under one of a higher level.")


def check_subject(level: BudgetHierarchyLevel, subject_id: uuid.UUID | None) -> None:
    if (level in NAMES_A_SUBJECT) != (subject_id is not None):
        raise ValidationError("Name the cycle, event or school this budget is for, and only for those levels.")


def require_spendable(status: BudgetStatus, starts_on: date, ends_on: date, on: date) -> None:
    if status is not BudgetStatus.ACTIVE:
        raise ConflictError("Money is only committed against an active budget.")
    if not starts_on <= on <= ends_on:
        raise ConflictError("This budget does not cover today.")


# --- One line's ceiling ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class LineFigures:
    original_approved_minor: int
    approved_minor: int
    variance_override_minor: int = 0
    encumbered_minor: int = 0
    disbursed_minor: int = 0
    cumulative_virement_out_minor: int = 0

    @property
    def ceiling_minor(self) -> int:
        return self.approved_minor + self.variance_override_minor

    @property
    def committed_minor(self) -> int:
        return self.encumbered_minor + self.disbursed_minor

    @property
    def headroom_minor(self) -> int:
        return self.ceiling_minor - self.committed_minor

    @property
    def movable_minor(self) -> int:
        """What a virement may take. An override lets this line overspend; it is not money to give to another."""
        return max(0, self.approved_minor - self.committed_minor)

    def require_headroom(self, amount_minor: int) -> None:
        if amount_minor > self.headroom_minor:
            raise BudgetExceededError(details={"headroom_minor": self.headroom_minor})


def within_bps(part_minor: int, whole_minor: int, bps: int) -> bool:
    return part_minor * BPS <= whole_minor * bps


def check_override(figures: LineFigures, amount_minor: int) -> None:
    """Every override of a line counts together, so several small ones cannot pass the limit."""
    if not within_bps(figures.variance_override_minor + amount_minor, figures.approved_minor, MAX_VARIANCE_BPS):
        raise ConflictError("What is allowed above a line's ceiling cannot pass 15% of what was approved for it.")


# --- Virements ------------------------------------------------------------------------------------


def virement_tier(
    *,
    same_committee: bool,
    source: LineFigures,
    amount_minor: int,
    minor_virement_max_minor: int,
) -> VirementTier:
    """How much agreement a move needs. Earlier moves out of the line count, so a large one cannot be split."""
    if not same_committee:
        return VirementTier.CROSS_COMMITTEE
    moved = source.cumulative_virement_out_minor + amount_minor
    is_minor = amount_minor <= minor_virement_max_minor and within_bps(
        moved, source.original_approved_minor, MAX_MINOR_VIREMENT_BPS
    )
    return VirementTier.INTRA_MINOR if is_minor else VirementTier.INTRA_MAJOR


def after_virement(source: LineFigures, target: LineFigures, amount_minor: int) -> tuple[int, int]:
    """What each line is approved for afterwards."""
    if amount_minor > source.movable_minor:
        raise BudgetExceededError(
            "The line this comes from does not have that much left uncommitted.",
            details={"movable_minor": source.movable_minor},
        )
    remaining = source.approved_minor - amount_minor
    if not within_bps(source.variance_override_minor, remaining, MAX_VARIANCE_BPS):
        raise ConflictError("What is allowed above this line's ceiling would pass 15% of what is left approved for it.")
    received = target.approved_minor + amount_minor
    if received > MAX_MINOR:
        raise ConflictError("This amount would take the line above the largest ceiling that can be recorded.")
    return remaining, received


# --- Restricted money -----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Spending:
    """One use of a pool's money, as far as is known. What is not known never satisfies a covenant about it."""

    committee_id: uuid.UUID | None
    category: BudgetCategory | None
    on: date


@dataclass(frozen=True, slots=True)
class PoolRestrictionSpec:
    """What the money of a pool may be used for. An empty list or date sets no limit of that sort."""

    kind: RestrictionKind = RestrictionKind.UNRESTRICTED
    allowed_committee_ids: frozenset[uuid.UUID] = frozenset()
    allowed_categories: frozenset[BudgetCategory] = frozenset()
    max_admin_overhead_bps: int | None = None
    available_from: date | None = None
    expires_on: date | None = None

    def check(self) -> PoolRestrictionSpec:
        limits_use = bool(self.allowed_committee_ids or self.allowed_categories)
        limits_time = self.available_from is not None or self.expires_on is not None
        if self.kind is RestrictionKind.UNRESTRICTED and (
            limits_use or limits_time or self.max_admin_overhead_bps is not None
        ):
            raise ValidationError("An unrestricted pool sets no conditions.")
        if self.kind is RestrictionKind.DONOR_RESTRICTED_PURPOSE and not limits_use:
            raise ValidationError("Name the committees or categories this money is restricted to.")
        if self.kind is RestrictionKind.DONOR_RESTRICTED_TIME and not limits_time:
            raise ValidationError("Give the dates this money is restricted to.")
        if self.max_admin_overhead_bps is not None and not 0 <= self.max_admin_overhead_bps <= BPS:
            raise ValidationError("The limit for running costs is between 0% and 100%.")
        if self.available_from and self.expires_on and self.expires_on < self.available_from:
            raise ValidationError("The restriction ends before it starts.")
        return self

    def require_allows(self, use: Spending) -> None:
        if self.allowed_committee_ids and use.committee_id not in self.allowed_committee_ids:
            raise PoolRestrictionError("This money is restricted to other committees.")
        if self.allowed_categories and use.category not in self.allowed_categories:
            raise PoolRestrictionError("This money is restricted to other categories.")
        if self.available_from is not None and use.on < self.available_from:
            raise PoolRestrictionError("This money cannot be used yet.")
        if self.expires_on is not None and use.on > self.expires_on:
            raise PoolRestrictionError("The time this money could be used in has passed.")

    def require_overhead(self, *, overhead_minor: int, received_minor: int) -> None:
        """``overhead_minor`` counts what is reserved, what was spent and what is asked for now."""
        if self.max_admin_overhead_bps is not None and not within_bps(
            overhead_minor, received_minor, self.max_admin_overhead_bps
        ):
            raise PoolRestrictionError("This would pass the share of this money that may go to running costs.")

    def may_move_into(self, other: PoolRestrictionSpec) -> bool:
        """Whether every condition on this money still holds in ``other``. Moving it must never set it free."""
        if self.kind is RestrictionKind.UNRESTRICTED:
            return True
        return (
            _STRICTNESS[other.kind] >= _STRICTNESS[self.kind]
            and _as_narrow(other.allowed_committee_ids, self.allowed_committee_ids)
            and _as_narrow(other.allowed_categories, self.allowed_categories)
            and (
                self.max_admin_overhead_bps is None
                or (
                    other.max_admin_overhead_bps is not None
                    and other.max_admin_overhead_bps <= self.max_admin_overhead_bps
                )
            )
            and (
                self.available_from is None
                or (other.available_from is not None and other.available_from >= self.available_from)
            )
            and (self.expires_on is None or (other.expires_on is not None and other.expires_on <= self.expires_on))
        )


_STRICTNESS: Mapping[RestrictionKind, int] = {
    RestrictionKind.UNRESTRICTED: 0,
    RestrictionKind.BOARD_DESIGNATED: 1,
    RestrictionKind.DONOR_RESTRICTED_PURPOSE: 2,
    RestrictionKind.DONOR_RESTRICTED_TIME: 2,
}


def _as_narrow[T](inner: frozenset[T], outer: frozenset[T]) -> bool:
    return not outer or (bool(inner) and inner <= outer)


# --- Reservations ---------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Reservation:
    original_minor: int
    remaining_minor: int
    disbursed_minor: int = 0
    released_minor: int = 0

    def take(self, kind: EncumbranceEventKind, amount_minor: int) -> Reservation:
        if kind is EncumbranceEventKind.RESERVED:
            raise ValueError("An encumbrance is reserved once, when it is made.")
        if self.remaining_minor == 0:
            raise InvalidTransitionError("Nothing of this is reserved any more.")
        if not 0 < amount_minor <= self.remaining_minor:
            raise ValidationError(
                "Enter an amount above zero and no more than what is still reserved.",
                details={"remaining_minor": self.remaining_minor},
            )
        paid = amount_minor if kind is EncumbranceEventKind.DISBURSED else 0
        return Reservation(
            self.original_minor,
            self.remaining_minor - amount_minor,
            self.disbursed_minor + paid,
            self.released_minor + amount_minor - paid,
        )


def check_line_count(lines: Sequence[object]) -> None:
    if not 1 <= len(lines) <= MAX_BUDGET_LINES:
        raise ValidationError(f"A budget has between 1 and {MAX_BUDGET_LINES} lines.")

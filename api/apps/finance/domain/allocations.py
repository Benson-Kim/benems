"""An allocation's life: who may approve it, and what each step does to the money behind it.

Approving reserves the full amount on the fund pool and the budget line. Paying moves it from reserved to
spent. Reversing gives it back, from reserved or from spent. A reversed allocation stays on record; a
correction is a new draft.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from enum import StrEnum

from apps.platform.domain.errors import ConflictError, PermissionDeniedError


class AllocationStatus(StrEnum):
    DRAFT = "DRAFT"
    APPROVED = "APPROVED"
    PAID = "PAID"
    REVERSED = "REVERSED"
    DISCARDED = "DISCARDED"


class AllocationStep(StrEnum):
    APPROVE = "APPROVE"
    PAY = "PAY"
    REVERSE = "REVERSE"
    DISCARD = "DISCARD"


class MovementKind(StrEnum):
    DEPOSIT = "DEPOSIT"
    WITHDRAWAL = "WITHDRAWAL"
    RESERVE = "RESERVE"
    RELEASE = "RELEASE"
    SPEND = "SPEND"
    REFUND = "REFUND"


@dataclass(frozen=True, slots=True)
class Effect:
    """What one unit of a movement does to each balance."""

    balance: int = 0
    reserved: int = 0
    spent: int = 0


EFFECTS: Mapping[MovementKind, Effect] = {
    MovementKind.DEPOSIT: Effect(balance=1),
    MovementKind.WITHDRAWAL: Effect(balance=-1),
    MovementKind.RESERVE: Effect(reserved=1),
    MovementKind.RELEASE: Effect(reserved=-1),
    MovementKind.SPEND: Effect(reserved=-1, spent=1),
    MovementKind.REFUND: Effect(spent=-1),
}


@dataclass(frozen=True, slots=True)
class Outcome:
    status: AllocationStatus
    movement: MovementKind | None


STEPS: Mapping[tuple[AllocationStatus, AllocationStep], Outcome] = {
    (AllocationStatus.DRAFT, AllocationStep.APPROVE): Outcome(AllocationStatus.APPROVED, MovementKind.RESERVE),
    (AllocationStatus.DRAFT, AllocationStep.DISCARD): Outcome(AllocationStatus.DISCARDED, None),
    (AllocationStatus.APPROVED, AllocationStep.PAY): Outcome(AllocationStatus.PAID, MovementKind.SPEND),
    (AllocationStatus.APPROVED, AllocationStep.REVERSE): Outcome(AllocationStatus.REVERSED, MovementKind.RELEASE),
    (AllocationStatus.PAID, AllocationStep.REVERSE): Outcome(AllocationStatus.REVERSED, MovementKind.REFUND),
}

# Whether someone may keep editing an allocation they drafted. Approval and payment stay with someone else.
DRAFTERS_KEEP_EDITING = True


def take_step(status: AllocationStatus, step: AllocationStep) -> Outcome:
    outcome = STEPS.get((status, step))
    if outcome is None:
        raise ConflictError(f"An allocation that is {status.lower()} cannot be changed that way.")
    return outcome


def needs_second_person(status: AllocationStatus, step: AllocationStep) -> bool:
    """Whether the step is closed to everyone who shaped the allocation: it commits money, says money was paid,
    or says paid money came back."""
    return step in {AllocationStep.APPROVE, AllocationStep.PAY} or (
        step == AllocationStep.REVERSE and status == AllocationStatus.PAID
    )


def assert_editable(status: AllocationStatus, editor: uuid.UUID, contributors: Collection[uuid.UUID]) -> None:
    if status != AllocationStatus.DRAFT:
        raise ConflictError("Only a draft allocation can be edited. Reverse it and draft a new one.")
    if editor in contributors and not DRAFTERS_KEEP_EDITING:
        raise PermissionDeniedError("Someone else must edit an allocation you drafted.")


def with_contributor(contributors: Collection[uuid.UUID], person: uuid.UUID) -> list[uuid.UUID]:
    """The list only ever grows: it decides who may not approve."""
    return [*contributors, *([] if person in contributors else [person])]

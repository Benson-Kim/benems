"""Mission allocations: drafted by some, approved by someone else, then paid or reversed.

Each step that moves money changes the pool, the line and the allocation together and adds one ledger row, under
the locks of apps.finance.services.locks.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.finance.domain.allocations import (
    AllocationStatus,
    AllocationStep,
    MovementKind,
    assert_editable,
    needs_second_person,
    take_step,
    with_contributor,
)
from apps.finance.domain.students import student_directory
from apps.finance.models import (
    EventBudgetLine,
    FundMovement,
    MissionAllocation,
    RecipientKind,
    SupportKind,
)
from apps.finance.selectors.allocations import get_allocation
from apps.finance.services.budgets import assert_open
from apps.finance.services.locks import Held, lock_finance
from apps.identity.domain.policy import Action, AuthorizationContext, PolicyDecision
from apps.identity.domain.roles import ScopeType
from apps.identity.models import AppUser, ScopeNode
from apps.identity.services.authorization import authorize
from apps.missions.selectors.events import get_mission
from apps.platform.domain.errors import ConflictError, ValidationError
from apps.platform.http.etag import IfMatch
from apps.platform.services.acting import elevated, event_scope, record_success
from apps.platform.services.sensitive_reads import guard_sensitive_read

ACTION_FOR = {
    AllocationStep.APPROVE: Action.ALLOCATION_APPROVE,
    AllocationStep.PAY: Action.ALLOCATION_PAY,
    AllocationStep.REVERSE: Action.ALLOCATION_WITHDRAW_APPROVAL,
    AllocationStep.DISCARD: Action.ALLOCATION_ARCHIVE,
}


@dataclass(frozen=True, slots=True)
class Terms:
    """Everything about an allocation that its approver agrees to."""

    budget_line_id: uuid.UUID
    amount_minor: int
    purpose: str
    support_kind: SupportKind
    recipient_kind: RecipientKind
    beneficiary_id: uuid.UUID | None = None
    school_id: uuid.UUID | None = None
    need: str = ""
    people_count: int | None = None


def _terms_of(allocation: MissionAllocation) -> Terms:
    return Terms(
        budget_line_id=allocation.budget_line_id,
        amount_minor=allocation.amount_minor,
        purpose=allocation.purpose,
        support_kind=SupportKind(allocation.support_kind),
        recipient_kind=RecipientKind(allocation.recipient_kind),
        beneficiary_id=allocation.beneficiary_id,
        school_id=allocation.school_id,
        need=allocation.need,
        people_count=allocation.people_count,
    )


TERM_FIELDS = (
    "budget_line",
    "currency",
    "amount_minor",
    "purpose",
    "support_kind",
    "recipient_kind",
    "beneficiary_id",
    "school",
    "school_kind",
    "need",
    "people_count",
)


def _apply_terms(allocation: MissionAllocation, terms: Terms, line: EventBudgetLine) -> None:
    allocation.budget_line = line
    allocation.currency = line.currency
    allocation.amount_minor = terms.amount_minor
    allocation.purpose = terms.purpose
    allocation.support_kind = terms.support_kind.value
    allocation.recipient_kind = terms.recipient_kind.value
    allocation.beneficiary_id = terms.beneficiary_id
    allocation.school_id = terms.school_id
    allocation.school_kind = ScopeType.SCHOOL.value if terms.school_id else None
    allocation.need = terms.need
    allocation.people_count = terms.people_count


def _assert_recipient(user: AppUser, terms: Terms) -> None:
    """One recipient of the chosen kind and nothing left over from another kind."""
    named = (terms.beneficiary_id is not None, terms.school_id is not None, bool(terms.need))
    expected = {
        RecipientKind.BENEFICIARY: (True, False, False),
        RecipientKind.SCHOOL: (False, True, False),
        RecipientKind.NEED: (False, False, True),
    }[terms.recipient_kind]
    if named != expected:
        raise ValidationError("Give exactly one recipient, of the kind you chose.")
    if (terms.people_count is None) != (terms.recipient_kind == RecipientKind.BENEFICIARY):
        raise ValidationError("Give the number of people helped for a school or a need, and only for those.")
    if terms.beneficiary_id is not None and not student_directory().can_receive_support(terms.beneficiary_id):
        raise ValidationError("Choose a student the programme supports by name, or support their school instead.")
    if terms.school_id is not None:
        with elevated(user):
            registered = ScopeNode.objects.filter(pk=terms.school_id, kind=ScopeType.SCHOOL.value).exists()
        if not registered:
            raise ValidationError("Choose a registered school.")


def _authorize(
    user: AppUser, action: Action, event_id: uuid.UUID, now: datetime, barred: frozenset[str] = frozenset()
) -> PolicyDecision:
    return authorize(
        user, action, AuthorizationContext(now=now, required_scope=event_scope(event_id), disallow_actor_ids=barred)
    )


def _line_of_event(held: Held, line_id: uuid.UUID, event_id: uuid.UUID) -> EventBudgetLine:
    line = held.lines[line_id]
    if line.event_id != event_id:
        raise ValidationError("Choose a budget line of this mission.")
    return line


def _known_line(line_id: uuid.UUID, event_id: uuid.UUID) -> None:
    """Checked before locking, so a line of another event is neither locked nor revealed."""
    if not EventBudgetLine.objects.filter(pk=line_id, event_id=event_id).exists():
        raise ValidationError("Choose a budget line of this mission.")


def create_allocation(
    user: AppUser, event_id: uuid.UUID, terms: Terms, now: datetime | None = None
) -> MissionAllocation:
    now = now or timezone.now()
    get_mission(user, event_id, now)
    decision = _authorize(user, Action.ALLOCATION_EDIT, event_id, now)
    _assert_recipient(user, terms)
    _known_line(terms.budget_line_id, event_id)
    held = lock_finance(user, lines=[terms.budget_line_id])
    assert_open(held.events[event_id])
    allocation = MissionAllocation(mission_id=event_id, contributor_user_ids=[user.pk], created_at=now, updated_at=now)
    _apply_terms(allocation, terms, _line_of_event(held, terms.budget_line_id, event_id))
    _save_draft(allocation, lambda: allocation.save(force_insert=True))
    record_success(
        user, decision, "finance.allocation.create", "allocation", allocation.pk, {"event_id": str(event_id)}
    )
    return allocation


def _save_draft(allocation: MissionAllocation, save: Any) -> None:
    try:
        with transaction.atomic():
            save()
    except IntegrityError:
        if allocation.beneficiary_id is None:
            raise
        raise ConflictError("This student already has an allocation of that kind on this mission.") from None


def _count_read(user: AppUser, allocation: MissionAllocation) -> None:
    """A change answers with the whole allocation, which says who receives support when it names a student."""
    if allocation.beneficiary_id is not None:
        guard_sensitive_read(actor_id=user.pk, resource_type="allocation", record_ids=[allocation.pk])


def edit_allocation(
    user: AppUser,
    allocation_id: uuid.UUID,
    changes: Mapping[str, Any],
    if_match: IfMatch,
    now: datetime | None = None,
) -> MissionAllocation:
    """Change a draft's terms. Whoever does so joins its contributors and can never approve it."""
    now = now or timezone.now()
    found = get_allocation(user, allocation_id, now)
    decision = _authorize(user, Action.ALLOCATION_EDIT, found.mission_id, now)
    target_line = changes.get("budget_line_id", found.budget_line_id)
    _known_line(target_line, found.mission_id)
    held = lock_finance(user, lines=[target_line], allocations=[allocation_id])
    allocation = held.allocations[allocation_id]
    if_match.check(allocation.version)
    assert_editable(AllocationStatus(allocation.status), user.pk, allocation.contributor_user_ids)
    assert_open(held.events[allocation.mission_id])
    before = _terms_of(allocation)
    terms = replace(before, **changes)
    changed: tuple[str, ...] = ()
    if terms != before:
        _assert_recipient(user, terms)
        _apply_terms(allocation, terms, _line_of_event(held, terms.budget_line_id, allocation.mission_id))
        allocation.contributor_user_ids = with_contributor(allocation.contributor_user_ids, user.pk)
        changed = (*TERM_FIELDS, "contributor_user_ids")
    _save_draft(allocation, lambda: allocation.save_revision(changed, now))
    _count_read(user, allocation)
    record_success(
        user,
        decision,
        "finance.allocation.update",
        "allocation",
        allocation.pk,
        {"contributors": len(allocation.contributor_user_ids)},
    )
    return allocation


def take_allocation_step(
    user: AppUser,
    allocation_id: uuid.UUID,
    step: AllocationStep,
    *,
    if_match: IfMatch,
    reason: str = "",
    now: datetime | None = None,
) -> MissionAllocation:
    """Approve, pay, reverse or discard.

    Whoever shaped the allocation can neither approve it, record its payment nor take the payment back. They may
    still let go of a reservation that was never paid, which only returns money to the pool.
    """
    now = now or timezone.now()
    reason = reason.strip()
    action = ACTION_FOR[step]
    event_id = get_allocation(user, allocation_id, now).mission_id
    decision = _authorize(user, action, event_id, now)
    held = lock_finance(user, allocations=[allocation_id])
    allocation = held.allocations[allocation_id]
    if_match.check(allocation.version)
    before = AllocationStatus(allocation.status)
    outcome = take_step(before, step)
    if needs_second_person(before, step):
        contributors = frozenset(str(person) for person in allocation.contributor_user_ids)
        decision = _authorize(user, action, event_id, now, contributors)
    changed = ["status"]
    if step in {AllocationStep.APPROVE, AllocationStep.PAY}:
        assert_open(held.events[event_id])
    if step == AllocationStep.APPROVE:
        allocation.approved_by, allocation.approved_at = user, now
        changed += ["approved_by", "approved_at"]
    if step in {AllocationStep.REVERSE, AllocationStep.DISCARD}:
        if not reason:
            raise ValidationError("Give a reason.")
        allocation.closed_reason = reason
        changed.append("closed_reason")
    allocation.status = outcome.status.value
    with elevated(user):
        # The database accepts the new status only when the movement behind it is already on the ledger.
        if outcome.movement is not None:
            _move_money(user, held, allocation, outcome.movement, reason, now)
        allocation.save_revision(changed, now)
    _count_read(user, allocation)
    record_success(
        user,
        decision,
        f"finance.allocation.{step.lower()}",
        "allocation",
        allocation.pk,
        {"status": allocation.status, "amount_minor": allocation.amount_minor, "currency": allocation.currency},
    )
    return allocation


def _move_money(
    user: AppUser, held: Held, allocation: MissionAllocation, kind: MovementKind, reason: str, now: datetime
) -> None:
    line = held.lines[allocation.budget_line_id]
    pool = held.pool_of(line)
    if pool is None:
        raise ConflictError("This budget line has no fund pool yet.")
    pool.post_movement(kind, allocation.amount_minor)
    line.post_movement(kind, allocation.amount_minor)
    pool.save_revision(("reserved_minor", "spent_minor"), now)
    line.save_revision(("reserved_minor", "spent_minor"), now)
    FundMovement.objects.create(
        fund_pool=pool,
        budget_line=line,
        allocation=allocation,
        kind=kind.value,
        amount_minor=allocation.amount_minor,
        reason=reason,
        actor=user,
        created_at=now,
    )

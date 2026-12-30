"""Money set aside on a mission: drafted by one person, approved by a second, paid by a third.

What an allocation to a student says in words is sealed under that student's key before it is stored, so an
erasure can reach it even once the allocation is paid and can never change.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from apps.beneficiaries.services.sealed_text import reveal, seal_text
from apps.finance.adapters import Gateways
from apps.finance.domain import rules
from apps.finance.domain.enums import AllocationStatus, SupportKind
from apps.finance.domain.errors import CurrencyMismatchError, DuplicateAllocationError
from apps.finance.locks import Step, before_locking
from apps.finance.models import MissionAllocation
from apps.finance.services import journal, ledger
from apps.finance.services.context import (
    ALLOCATION,
    Caller,
    People,
    amount_change,
    event_scope,
    find,
    hold_event,
    hold_line,
    hold_pool,
    lock,
    require_unmoved,
    save_or_explain,
    writing,
)
from apps.finance.services.encumbrances import pay_allocation
from apps.identity.domain.policy import Action, PolicyDecision
from apps.identity.models import AppUser
from apps.identity.services.custody import refuse_own_appointee, require_still_trusted
from apps.platform.domain.errors import ConflictError, ValidationError
from apps.platform.domain.money import Currency
from apps.platform.records import VersionGuard
from apps.platform.services.personal_data import ERASED_TEXT
from apps.schools.services.schools import hold_active_school

WHAT = "Allocation"
RECIPIENT_FIELDS = ("recipient_kind", "beneficiary_id", "school_id", "need_label", "recipient_count")
_NO_WITHDRAWAL = {"withdrawn_by_id": None, "withdrawn_at": None, "withdrawal_reason": ""}


def _refusals() -> dict[str, ConflictError]:
    return {"finance_allocation_one_active_beneficiary_support": DuplicateAllocationError()}


@dataclass(frozen=True, slots=True)
class AllocationDetails:
    recipient: rules.Recipient
    support_kind: SupportKind
    description: str
    currency: Currency
    amount_minor: int
    budget_line_id: uuid.UUID | None = None


# --- Holding what an allocation points at ---------------------------------------------------------


def _stored(recipient: rules.Recipient) -> dict[str, object]:
    return {
        "recipient_kind": recipient.kind.value,
        "beneficiary_id": recipient.beneficiary_id,
        "school_id": recipient.school_id,
        "need_label": recipient.need_label,
        "recipient_count": recipient.recipient_count,
    }


def _hold_students(*beneficiary_ids: uuid.UUID | None) -> None:
    for beneficiary_id in sorted({one for one in beneficiary_ids if one is not None}):
        Gateways.students.hold(beneficiary_id)


def _hold_recipient(recipient: rules.Recipient, *, before: uuid.UUID | None = None) -> None:
    """Keep the recipient as it is, and refuse one that may not receive anything now. ``before`` is the student
    it is taken from, whose records must not move meanwhile either."""
    if recipient.school_id is not None:
        before_locking(Step.SCHOOL, [recipient.school_id])
        hold_active_school(recipient.school_id)
    _hold_students(recipient.beneficiary_id, before)
    if recipient.beneficiary_id is not None:
        Gateways.students.require_eligible(recipient.beneficiary_id)


def _refuse_second_support(
    caller: Caller, event_id: uuid.UUID, recipient: rules.Recipient, support: str, own_id: uuid.UUID | None = None
) -> None:
    """One active allocation of a kind for each person, under whichever of their merged records it was made."""
    if recipient.beneficiary_id is None:
        return
    with caller.elevated():
        taken = MissionAllocation.objects.filter(
            event_id=event_id,
            beneficiary__in=Gateways.students.records_of(recipient.beneficiary_id),
            support_kind=support,
            archived_at__isnull=True,
        )
        if own_id is not None:
            taken = taken.exclude(pk=own_id)
        if taken.exists():
            raise DuplicateAllocationError()


def _kept(recipient_id: uuid.UUID | None, text: str) -> str:
    return seal_text(recipient_id, text) if recipient_id is not None else text.strip()


def _kept_even_if_erased(recipient_id: uuid.UUID | None, text: str) -> str:
    """For steps that take something back: they stay possible once the student has been erased, but nothing new
    may be written about that person."""
    try:
        return _kept(recipient_id, text)
    except ConflictError:
        return ERASED_TEXT


def _readable(allocation: MissionAllocation, name: str) -> str:
    """One text of a row that will be saved again, so the row itself keeps the sealed form."""
    if not allocation.names_a_student:
        return str(getattr(allocation, name))
    copy = MissionAllocation(beneficiary_id=allocation.beneficiary_id, **{name: getattr(allocation, name)})
    reveal([copy], name)
    return str(getattr(copy, name))


def _drafters_and_approver(allocation_id: uuid.UUID) -> People:
    def people() -> list[uuid.UUID]:
        row = find(MissionAllocation.objects.all(), allocation_id, WHAT)
        return [*row.drafted_by_ids, *([row.approved_by_id] if row.approved_by_id else [])]

    return people


def _hold_its_line(caller: Caller, seen: MissionAllocation) -> None:
    """Keep its budget line as it is, and refuse one that no longer takes charges."""
    if seen.budget_line_id is not None:
        hold_line(caller, seen.budget_line_id, seen.event_id)


def _hold(seen: MissionAllocation, expected: VersionGuard) -> MissionAllocation:
    allocation = lock(MissionAllocation, seen.pk, WHAT)
    expected.check(allocation.version)
    require_unmoved(seen, allocation, "budget_line_id", "drafted_by_ids", "approved_by_id", *RECIPIENT_FIELDS)
    return allocation


def _finish(caller: Caller, decision: PolicyDecision, step: str, row: MissionAllocation, **metadata: Any) -> None:
    caller.finish(
        decision, f"finance.allocation.{step}", ALLOCATION, row.pk, {"event_id": str(row.event_id), **metadata}
    )


# --- Drafting -------------------------------------------------------------------------------------


def create_allocation(
    user: AppUser, event_id: uuid.UUID, details: AllocationDetails, *, now: datetime
) -> MissionAllocation:
    rules.check_amount(details.amount_minor)
    recipient = details.recipient.check()
    with writing(user, now) as caller:
        decision = caller.authorize(Action.ALLOCATION_EDIT, event_id=event_id)
        hold_event(event_id)
        _hold_recipient(recipient)
        _refuse_second_support(caller, event_id, recipient, details.support_kind)
        description = _kept(recipient.beneficiary_id, details.description)
        line = hold_line(caller, details.budget_line_id, event_id) if details.budget_line_id else None
        rules.settle_currency(
            details.currency,
            requested=details.currency,
            line=Currency(line.currency) if line else None,
            amount_sent=True,
        )
        allocation = MissionAllocation(
            event_id=event_id,
            budget_line=line,
            **_stored(recipient),
            support_kind=details.support_kind.value,
            description=description,
            currency=details.currency.value,
            amount_minor=details.amount_minor,
            drafted_by_ids=[user.pk],
            created_by=user,
            created_at=now,
            updated_at=now,
        )
        save_or_explain(lambda: allocation.save(force_insert=True), _refusals())
        _finish(
            caller,
            decision,
            "create",
            allocation,
            recipient_kind=recipient.kind.value,
            amount_minor=allocation.amount_minor,
            currency=allocation.currency,
        )
        return allocation


def edit_allocation(
    user: AppUser,
    allocation_id: uuid.UUID,
    changes: Mapping[str, Any],
    *,
    recipient: rules.Recipient | None,
    expected: VersionGuard,
    now: datetime,
) -> MissionAllocation:
    """``changes`` holds only the fields to change; ``recipient`` is None when it stays as it is. Whoever changes
    an allocation counts among its drafters from then on."""
    with writing(user, now) as caller:
        seen = find(MissionAllocation.objects.all(), allocation_id, WHAT)
        event_id = seen.event_id
        decision = caller.authorize(Action.ALLOCATION_EDIT, event_id=event_id)
        hold_event(event_id)
        after = (recipient or seen.recipient).check()
        moves = after != seen.recipient
        if moves and "description" not in changes:
            raise ValidationError("Describe what this pays for again when you change who it is for.")
        _hold_recipient(after, before=seen.beneficiary_id)
        support = str(changes.get("support_kind", seen.support_kind))
        _refuse_second_support(caller, event_id, after, support, allocation_id)
        values = dict(changes)
        if "description" in values:
            text = values.pop("description").strip()
            if moves or text != _readable(seen, "description"):
                values["description"] = _kept(after.beneficiary_id, text)
        if moves:
            # What was written when an approval was withdrawn is about the earlier recipient.
            values |= {**_stored(after), **_NO_WITHDRAWAL}
        line_id = values.get("budget_line_id", seen.budget_line_id)
        line = hold_line(caller, line_id, event_id) if line_id is not None else None
        allocation = _hold(seen, expected)
        if "amount_minor" in values:
            rules.check_amount(values["amount_minor"])
        values["currency"] = rules.settle_currency(
            Currency(allocation.currency),
            requested=values.get("currency"),
            line=Currency(line.currency) if line else None,
            amount_sent="amount_minor" in values,
        ).value
        before = (allocation.currency, allocation.amount_minor)
        changed: list[str] = []
        save_or_explain(lambda: changed.extend(allocation.redraft(values, user, now)), _refusals())
        _finish(
            caller,
            decision,
            "edit",
            allocation,
            fields=sorted(changed),
            **amount_change(before, (allocation.currency, allocation.amount_minor)),
        )
        return allocation


# --- Approving, sending back and paying -----------------------------------------------------------


def _independent_of(caller: Caller, action: Action, event_id: uuid.UUID, earlier: Mapping[uuid.UUID, Action]) -> None:
    """Everyone who took an earlier step can still sign in, and none of them just appointed the caller or was
    just appointed by them."""
    for person_id, step in earlier.items():
        person = caller.colleague(person_id)
        require_still_trusted(person)
        refuse_own_appointee(
            caller.user, person, action, now=caller.now, second_action=step, scope=event_scope(event_id)
        )


def approve_allocation(
    user: AppUser, allocation_id: uuid.UUID, *, expected: VersionGuard, now: datetime
) -> MissionAllocation:
    with writing(user, now, people=_drafters_and_approver(allocation_id)) as caller:
        seen = find(MissionAllocation.objects.all(), allocation_id, WHAT)
        decision = caller.authorize(Action.ALLOCATION_APPROVE, event_id=seen.event_id, disallow=seen.drafted_by_ids)
        hold_event(seen.event_id)
        _hold_recipient(seen.recipient)
        _hold_its_line(caller, seen)
        allocation = _hold(seen, expected)
        rules.move_allocation(AllocationStatus(allocation.status), AllocationStatus.APPROVED)
        _independent_of(
            caller,
            Action.ALLOCATION_APPROVE,
            allocation.event_id,
            dict.fromkeys(allocation.drafted_by_ids, Action.ALLOCATION_EDIT),
        )
        allocation.approve(user, now)
        _finish(
            caller,
            decision,
            "approve",
            allocation,
            amount_minor=allocation.amount_minor,
            currency=allocation.currency,
        )
        return allocation


def withdraw_approval(
    user: AppUser, allocation_id: uuid.UUID, reason: str, *, expected: VersionGuard, now: datetime
) -> MissionAllocation:
    with writing(user, now) as caller:
        seen = find(MissionAllocation.objects.all(), allocation_id, WHAT)
        decision = caller.authorize(Action.ALLOCATION_WITHDRAW_APPROVAL, event_id=seen.event_id)
        hold_event(seen.event_id, to_change=False)
        _hold_students(seen.beneficiary_id)
        kept = _kept_even_if_erased(seen.beneficiary_id, reason)
        allocation = _hold(seen, expected)
        approver = allocation.approved_by_id
        allocation.withdraw_approval(user, kept, now)
        _finish(caller, decision, "withdraw_approval", allocation, approved_by=str(approver))
        return allocation


def disburse_allocation(
    user: AppUser,
    allocation_id: uuid.UUID,
    *,
    fund_pool_id: uuid.UUID,
    reference: str,
    expected: VersionGuard,
    now: datetime,
) -> MissionAllocation:
    """Pay an approved allocation out of a pool, for good. Only someone who may see the pools can name one."""
    with writing(user, now, people=_drafters_and_approver(allocation_id)) as caller:
        seen = find(MissionAllocation.objects.all(), allocation_id, WHAT)
        earlier = dict.fromkeys(seen.drafted_by_ids, Action.ALLOCATION_EDIT)
        if seen.approved_by_id is not None:
            earlier[seen.approved_by_id] = Action.ALLOCATION_APPROVE
        decision = caller.authorize(Action.ALLOCATION_DISBURSE, event_id=seen.event_id, disallow=earlier)
        caller.authorize(Action.FINANCE_POOL_VIEW)
        hold_event(seen.event_id)
        _hold_recipient(seen.recipient)
        pool = hold_pool(fund_pool_id)
        _hold_its_line(caller, seen)
        allocation = _hold(seen, expected)
        rules.move_allocation(AllocationStatus(allocation.status), AllocationStatus.DISBURSED)
        _independent_of(caller, Action.ALLOCATION_DISBURSE, allocation.event_id, earlier)
        if pool.currency != allocation.currency:
            raise CurrencyMismatchError(
                f"This pool holds {pool.currency}. Choose a pool that holds {allocation.currency}."
            )
        with caller.elevated():
            used = pay_allocation(user, pool, allocation, now)
        charged = {"line_id": str(used.budget_line_id), "encumbrance_id": str(used.pk)} if used else {}
        allocation.disburse(user, reference.strip(), now)
        debit = ledger.record_disbursement(allocation, pool, by=user, now=now)
        journal.count_movement(caller, debit)
        _finish(
            caller,
            decision,
            "disburse",
            allocation,
            pool_id=str(pool.pk),
            transfer_group_id=str(debit.transfer_group_id),
            amount_minor=allocation.amount_minor,
            currency=allocation.currency,
            **charged,
        )
        return allocation


# --- Archiving ------------------------------------------------------------------------------------


def archive_allocation(
    user: AppUser, allocation_id: uuid.UUID, reason: str, *, expected: VersionGuard, now: datetime
) -> MissionAllocation:
    with writing(user, now) as caller:
        seen = find(MissionAllocation.objects.all(), allocation_id, WHAT)
        decision = caller.authorize(Action.ALLOCATION_ARCHIVE, event_id=seen.event_id)
        hold_event(seen.event_id, to_change=False)
        _hold_students(seen.beneficiary_id)
        kept = _kept_even_if_erased(seen.beneficiary_id, reason)
        allocation = _hold(seen, expected)
        allocation.archive(user, kept, now)
        _finish(caller, decision, "archive", allocation)
        return allocation


def restore_allocation(
    user: AppUser, allocation_id: uuid.UUID, *, expected: VersionGuard, now: datetime
) -> MissionAllocation:
    with writing(user, now) as caller:
        seen = find(MissionAllocation.objects.all(), allocation_id, WHAT)
        decision = caller.authorize(Action.ALLOCATION_ARCHIVE, event_id=seen.event_id)
        hold_event(seen.event_id)
        _hold_recipient(seen.recipient)
        _refuse_second_support(caller, seen.event_id, seen.recipient, seen.support_kind, seen.pk)
        _hold_its_line(caller, seen)
        allocation = _hold(seen, expected)
        save_or_explain(lambda: allocation.restore(now), _refusals())
        _finish(caller, decision, "restore", allocation)
        return allocation


def delete_allocation(user: AppUser, allocation_id: uuid.UUID, *, expected: VersionGuard, now: datetime) -> None:
    with writing(user, now) as caller:
        seen = find(MissionAllocation.objects.all(), allocation_id, WHAT)
        decision = caller.authorize(Action.ALLOCATION_DELETE, event_id=seen.event_id)
        hold_event(seen.event_id, to_change=False)
        _hold_students(seen.beneficiary_id)
        allocation = _hold(seen, expected)
        rules.check_draft(AllocationStatus(allocation.status), "deleting")
        if allocation.archived_at is None:
            raise ConflictError("Archive this allocation before deleting it.")
        MissionAllocation.objects.filter(pk=allocation_id).delete()
        _finish(caller, decision, "delete", allocation)

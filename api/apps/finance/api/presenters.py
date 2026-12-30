from __future__ import annotations

import uuid
from collections.abc import Mapping
from datetime import datetime

from django.http import JsonResponse

from apps.finance.api import schemas as s
from apps.finance.domain.enums import (
    AllocationStatus,
    BudgetCategory,
    MovementKind,
    RecipientKind,
    RecordKind,
    RefundStatus,
    SupportKind,
    WithdrawalStatus,
)
from apps.finance.models import (
    EventBudgetLine,
    FinancialRecord,
    FundMovement,
    FundPool,
    FundPoolRefund,
    FundPoolWithdrawal,
)
from apps.finance.selectors.pages import AllocationView, Named, PoolMovementView
from apps.identity.api.endpoints import versioned_response
from apps.platform.domain.money import Currency

NO_NAME = "Unnamed account"


def person(people: Mapping[uuid.UUID, str], person_id: uuid.UUID) -> s.PersonRef:
    return s.PersonRef(id=person_id, name=people.get(person_id) or NO_NAME)


def someone(people: Mapping[uuid.UUID, str], person_id: uuid.UUID | None) -> s.PersonRef | None:
    return person(people, person_id) if person_id is not None else None


def pool(row: FundPool) -> s.FundPoolResponse:
    return s.FundPoolResponse(
        id=row.pk,
        version=row.version,
        code=row.code,
        name=row.name,
        currency=Currency(row.currency),
        balance_minor=row.balance_minor,
        archived_at=row.archived_at,
        archive_reason=row.archive_reason,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def withdrawal(view: Named[FundPoolWithdrawal]) -> s.WithdrawalResponse:
    row, people = view.row, view.people
    return s.WithdrawalResponse(
        id=row.pk,
        version=row.version,
        fund_pool_id=row.fund_pool_id,
        currency=Currency(row.currency),
        amount_minor=row.amount_minor,
        purpose=row.purpose,
        reference=row.reference,
        status=WithdrawalStatus(row.status),
        requested_by=person(people, row.requested_by_id),
        requested_at=row.created_at,
        decided_by=someone(people, row.approved_by_id),
        decided_at=row.approved_at,
        decision_note=row.decision_note,
        executed_by=someone(people, row.executed_by_id),
        executed_at=row.executed_at,
    )


def refund(view: Named[FundPoolRefund]) -> s.RefundResponse:
    row, people = view.row, view.people
    return s.RefundResponse(
        id=row.pk,
        version=row.version,
        fund_pool_id=row.fund_pool_id,
        payment_id=row.payment_id,
        payment_kind=MovementKind(row.payment.kind),
        paid_minor=-row.payment.delta_minor,
        paid_at=row.payment.recorded_at,
        currency=Currency(row.payment.currency),
        amount_minor=row.amount_minor,
        reference=row.reference,
        status=RefundStatus(row.status),
        recorded_by=person(people, row.recorded_by_id),
        recorded_at=row.created_at,
        confirmed_by=someone(people, row.confirmed_by_id),
        confirmed_at=row.confirmed_at,
        movement_id=row.movement_id,
        rejected_by=someone(people, row.rejected_by_id),
        rejected_at=row.rejected_at,
        rejection_reason=row.rejection_reason,
    )


def pool_movement(view: PoolMovementView) -> s.PoolMovementResponse:
    row = view.row
    return s.PoolMovementResponse(
        id=row.pk,
        transfer_group_id=row.transfer_group_id,
        kind=MovementKind(row.kind),
        currency=Currency(row.currency),
        delta_minor=row.delta_minor,
        reference=row.reference,
        allocation_id=row.allocation_id,
        withdrawal_id=row.withdrawal_id,
        fx_transfer_id=row.fx_transfer_id,
        refunds_id=row.refunds_id,
        refundable_minor=view.refundable_minor,
        cost_basis=[
            s.CostBasis(origin_currency=currency, origin_basis_minor=origin, functional_kes_minor=functional)
            for currency, origin, functional in view.cost
        ],
        recorded_by=person(view.people, row.recorded_by_id),
        recorded_at=row.recorded_at,
    )


def event_movement(view: Named[FundMovement]) -> s.EventMovementResponse:
    row = view.row
    if row.allocation_id is None:
        raise ValueError("A movement on an event always belongs to an allocation.")
    return s.EventMovementResponse(
        id=row.pk,
        kind=MovementKind(row.kind),
        currency=Currency(row.currency),
        delta_minor=row.delta_minor,
        reference=row.reference,
        allocation_id=row.allocation_id,
        refunds_id=row.refunds_id,
        recorded_by=person(view.people, row.recorded_by_id),
        recorded_at=row.recorded_at,
    )


def line(row: EventBudgetLine) -> s.BudgetLineResponse:
    return s.BudgetLineResponse(
        id=row.pk,
        version=row.version,
        event_id=row.event_id,
        category=BudgetCategory(row.category),
        description=row.description,
        currency=Currency(row.currency),
        planned_minor=row.planned_minor,
        archived_at=row.archived_at,
        archive_reason=row.archive_reason,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def record(row: FinancialRecord) -> s.FinancialRecordResponse:
    return s.FinancialRecordResponse(
        id=row.pk,
        version=row.version,
        event_id=row.event_id,
        budget_line_id=row.budget_line_id,
        kind=RecordKind(row.kind),
        description=row.description,
        counterparty=row.counterparty,
        reference=row.reference,
        currency=Currency(row.currency),
        amount_minor=row.amount_minor,
        occurred_on=row.occurred_on,
        receipt_document_id=row.receipt_document_id,
        archived_at=row.archived_at,
        archive_reason=row.archive_reason,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _recipient(view: AllocationView) -> s.AllocationRecipient:
    row, student = view.row, view.student
    return s.AllocationRecipient(
        kind=RecipientKind(row.recipient_kind),
        beneficiary_id=row.beneficiary_id,
        merged_into_id=student.merged_into_id if student else None,
        school_id=row.school_id,
        need_label=row.need_label,
        recipient_count=row.recipient_count,
        name=student.name if student else view.school_name or row.need_label,
        code=student.code if student else "",
    )


def _taken(person_id: uuid.UUID | None, at: datetime | None) -> tuple[uuid.UUID, datetime] | None:
    return (person_id, at) if person_id is not None and at is not None else None


def allocation(view: AllocationView) -> s.AllocationResponse:
    row, people = view.row, view.people
    approved = _taken(row.approved_by_id, row.approved_at)
    withdrawn = _taken(row.withdrawn_by_id, row.withdrawn_at)
    paid = _taken(row.disbursed_by_id, row.disbursed_at)
    return s.AllocationResponse(
        id=row.pk,
        version=row.version,
        event_id=row.event_id,
        budget_line_id=row.budget_line_id,
        recipient=_recipient(view),
        support_kind=SupportKind(row.support_kind),
        description=row.description,
        currency=Currency(row.currency),
        amount_minor=row.amount_minor,
        refunded_minor=view.refunded_minor,
        status=AllocationStatus(row.status),
        drafted_by=[person(people, drafter_id) for drafter_id in row.drafted_by_ids],
        approval=s.AllocationStep(by=person(people, approved[0]), at=approved[1]) if approved else None,
        withdrawn_approval=s.AllocationWithdrawnApproval(
            by=person(people, withdrawn[0]), at=withdrawn[1], reason=row.withdrawal_reason
        )
        if withdrawn
        else None,
        payment=s.AllocationPayment(by=person(people, paid[0]), at=paid[1], reference=row.disbursement_reference)
        if paid
        else None,
        archived_at=row.archived_at,
        archive_reason=row.archive_reason,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def pool_response(row: FundPool, status: int = 200) -> JsonResponse:
    return versioned_response(pool(row), row.version, status)


def withdrawal_response(view: Named[FundPoolWithdrawal], status: int = 200) -> JsonResponse:
    return versioned_response(withdrawal(view), view.row.version, status)


def refund_response(view: Named[FundPoolRefund], status: int = 200) -> JsonResponse:
    return versioned_response(refund(view), view.row.version, status)


def line_response(row: EventBudgetLine, status: int = 200) -> JsonResponse:
    return versioned_response(line(row), row.version, status)


def record_response(row: FinancialRecord, status: int = 200) -> JsonResponse:
    return versioned_response(record(row), row.version, status)


def allocation_response(view: AllocationView, status: int = 200) -> JsonResponse:
    return versioned_response(allocation(view), view.row.version, status)

from __future__ import annotations

from django.http import JsonResponse

from apps.finance.api import fx_schemas as s
from apps.finance.api.presenters import person, someone
from apps.finance.domain.enums import FxTransferStatus
from apps.finance.models import FXLot
from apps.finance.selectors.exchange import QuoteView, TransferView
from apps.identity.api.endpoints import versioned_response
from apps.platform.domain.money import Currency


def quote(view: QuoteView) -> s.FxQuoteResponse:
    row, people = view.row, view.people
    return s.FxQuoteResponse(
        id=row.pk,
        version=row.version,
        base_currency=Currency(row.base_currency),
        quote_currency=Currency(row.quote_currency),
        rate_scaled=row.rate_scaled,
        effective_date=row.effective_date,
        quote_source=row.quote_source,
        prior_rate_scaled=row.prior_rate_scaled,
        needs_approval=row.needs_approval,
        is_in_use=view.is_in_use,
        is_current=view.is_current,
        in_use_rate_scaled=view.in_use_rate_scaled,
        reviewed_rate_scaled=view.reviewed_rate_scaled,
        recorded_by=person(people, row.recorded_by_id),
        recorded_at=row.created_at,
        approved_by=someone(people, row.approved_by_id),
        approved_at=row.approved_at,
        rejected_by=someone(people, row.rejected_by_id),
        rejected_at=row.rejected_at,
        rejection_reason=row.rejection_reason,
    )


def quote_response(view: QuoteView, status: int = 200) -> JsonResponse:
    return versioned_response(quote(view), view.row.version, status)


def transfer(view: TransferView) -> s.FxTransferResponse:
    row, people = view.row, view.people
    return s.FxTransferResponse(
        id=row.pk,
        version=row.version,
        status=FxTransferStatus(row.status),
        source_pool_id=row.source_pool_id,
        source_pool_code=view.pool_codes[row.source_pool_id],
        source_currency=Currency(row.source_currency),
        dest_pool_id=row.dest_pool_id,
        dest_pool_code=view.pool_codes[row.dest_pool_id],
        dest_currency=Currency(row.dest_currency),
        rate_quote_id=row.rate_quote_id,
        rate_scaled=row.rate_scaled,
        functional_rate_scaled=row.functional_rate_scaled,
        rate_effective_date=view.rate_effective_date,
        corrected_rate_scaled=view.corrected.get(row.rate_quote_id),
        corrected_functional_rate_scaled=view.corrected.get(row.functional_quote_id)
        if row.functional_quote_id
        else None,
        is_rate_current=view.is_rate_current,
        source_debited_minor=row.source_debited_minor,
        source_wire_fee_minor=row.source_wire_fee_minor,
        intermediary_fee_minor=row.intermediary_fee_minor,
        net_converted_minor=row.net_converted_minor,
        gross_dest_minor=row.gross_dest_minor,
        dest_receiving_fee_minor=row.dest_receiving_fee_minor,
        settled_dest_minor=row.settled_dest_minor,
        reference=row.reference,
        initiated_by=person(people, row.initiated_by_id),
        initiated_at=row.created_at,
        approved_by=someone(people, row.approved_by_id),
        approved_at=row.approved_at,
        settled_by=someone(people, row.settled_by_id),
        settled_at=row.settled_at,
        cancelled_by=someone(people, row.cancelled_by_id),
        cancelled_at=row.cancelled_at,
        cancel_reason=row.cancel_reason,
        journal_batch_id=row.journal_batch_id,
    )


def transfer_response(view: TransferView, status: int = 200) -> JsonResponse:
    return versioned_response(transfer(view), view.row.version, status)


def lot(row: FXLot) -> s.FxLotResponse:
    return s.FxLotResponse(
        id=row.pk,
        fund_pool_id=row.fund_pool_id,
        currency=Currency(row.currency),
        origin_currency=Currency(row.origin_currency),
        movement_id=row.movement_id,
        acquired_on=row.acquired_on,
        acquired_lot_minor=row.acquired_lot_minor,
        acquired_origin_basis_minor=row.acquired_origin_basis_minor,
        acquired_functional_kes_minor=row.acquired_functional_kes_minor,
        remaining_lot_minor=row.remaining_lot_minor,
        remaining_origin_basis_minor=row.remaining_origin_basis_minor,
        remaining_functional_kes_minor=row.remaining_functional_kes_minor,
    )

"""Wires between pools in two currencies: one person fixes the figures, a second approves them, and somebody other
than the first records that the money arrived. Nothing moves before that last step."""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from apps.finance.domain import fx
from apps.finance.domain.enums import FxTransferStatus
from apps.finance.domain.errors import (
    QuoteCorrectedError,
    QuoteExpiredError,
    QuoteNotApprovedError,
    QuoteReplacedError,
    RateMissingError,
)
from apps.finance.domain.fx import FUNCTIONAL_CURRENCY
from apps.finance.domain.rules import local_day
from apps.finance.models import FundPool, FXConversionTransfer, FXRateQuote
from apps.finance.services import journal, ledger
from apps.finance.services.context import (
    FX_TRANSFER,
    Caller,
    People,
    find,
    hold_pool,
    lock_for_ledger,
    require_unmoved,
    writing,
)
from apps.finance.services.encumbrances import require_conditions_kept
from apps.finance.services.rates import corrected_rates, latest_quote
from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.identity.services.custody import refuse_own_appointee, require_independent, require_still_trusted
from apps.platform.domain.errors import ConflictError, ValidationError
from apps.platform.domain.money import Currency
from apps.platform.records import VersionGuard

WHAT = "Transfer"


@dataclass(frozen=True, slots=True)
class TransferDetails:
    source_pool_id: uuid.UUID
    dest_pool_id: uuid.UUID
    # The rates the person saw, which must still be the ones in use. The second one values a transfer in shillings when
    # neither pool holds them.
    rate_quote_id: uuid.UUID
    source_debited_minor: int
    functional_quote_id: uuid.UUID | None = None
    source_wire_fee_minor: int = 0
    intermediary_fee_minor: int = 0
    dest_receiving_fee_minor: int = 0
    reference: str = ""


def _hold_pools(ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, FundPool]:
    return {pool_id: hold_pool(pool_id) for pool_id in sorted(ids)}


def _require_current(quote: FXRateQuote, now: datetime) -> None:
    if not quote.is_usable:
        raise QuoteNotApprovedError()
    if not quote.is_current(local_day(now)):
        raise QuoteExpiredError()


def _seen_quote(caller: Caller, quote_id: uuid.UUID, source: Currency, dest: Currency) -> FXRateQuote:
    with caller.elevated():
        quote = find(FXRateQuote.objects.all(), quote_id, "Exchange rate")
        if (quote.base_currency, quote.quote_currency) != (source, dest):
            raise ValidationError(f"Choose a rate from {source} to {dest}.")
        _require_current(quote, caller.now)
        if latest_quote(source, dest) != quote:
            raise QuoteReplacedError()
        return quote


def _functional_quote(
    caller: Caller, quote_id: uuid.UUID | None, source: Currency, dest: Currency
) -> FXRateQuote | None:
    if FUNCTIONAL_CURRENCY in (source, dest):
        if quote_id is not None:
            raise ValidationError(f"A transfer to or from {FUNCTIONAL_CURRENCY} takes one rate only.")
        return None
    if quote_id is None:
        raise RateMissingError(
            f"This transfer needs a rate from {source} to {FUNCTIONAL_CURRENCY} as well, to value it. "
            "Record one if there is none, then start again."
        )
    return _seen_quote(caller, quote_id, source, FUNCTIONAL_CURRENCY)


def initiate_fx_transfer(user: AppUser, details: TransferDetails, *, now: datetime) -> FXConversionTransfer:
    if details.source_pool_id == details.dest_pool_id:
        raise ValidationError("Choose two different fund pools.")
    with writing(user, now) as caller:
        decision = caller.authorize(Action.FINANCE_POOL_MANAGE)
        pools = _hold_pools((details.source_pool_id, details.dest_pool_id))
        source_pool, dest_pool = pools[details.source_pool_id], pools[details.dest_pool_id]
        for pool in pools.values():
            pool.require_active()
        source, dest = Currency(source_pool.currency), Currency(dest_pool.currency)
        if source == dest:
            raise ValidationError("Both fund pools hold the same currency. Choose two that differ.")
        with caller.elevated():
            require_conditions_kept(source_pool, dest_pool, details.source_debited_minor)
        quote = _seen_quote(caller, details.rate_quote_id, source, dest)
        valued_by = _functional_quote(caller, details.functional_quote_id, source, dest)
        settlement = fx.compute_fx_settlement(
            source=source,
            dest=dest,
            source_debited_minor=details.source_debited_minor,
            source_wire_fee_minor=details.source_wire_fee_minor,
            intermediary_fee_minor=details.intermediary_fee_minor,
            dest_receiving_fee_minor=details.dest_receiving_fee_minor,
            rate_scaled=quote.rate_scaled,
            source_functional_rate_scaled=valued_by.rate_scaled if valued_by else None,
        )
        with caller.elevated():
            transfer = FXConversionTransfer.objects.create(
                source_pool=source_pool,
                source_currency=source.value,
                dest_pool=dest_pool,
                dest_currency=dest.value,
                rate_quote=quote,
                rate_scaled=quote.rate_scaled,
                functional_quote=valued_by,
                functional_rate_scaled=valued_by.rate_scaled if valued_by else None,
                source_debited_minor=details.source_debited_minor,
                source_wire_fee_minor=details.source_wire_fee_minor,
                intermediary_fee_minor=details.intermediary_fee_minor,
                net_converted_minor=settlement.net_converted_minor,
                gross_dest_minor=settlement.gross_dest_minor,
                dest_receiving_fee_minor=details.dest_receiving_fee_minor,
                settled_dest_minor=settlement.settled_dest_minor,
                reference=details.reference.strip(),
                initiated_by=user,
                created_at=now,
                updated_at=now,
            )
        caller.finish(
            decision,
            "finance.fxTransfer.initiate",
            FX_TRANSFER,
            transfer.pk,
            {
                "source_pool_id": str(source_pool.pk),
                "dest_pool_id": str(dest_pool.pk),
                "source_debited_minor": transfer.source_debited_minor,
                "settled_dest_minor": transfer.settled_dest_minor,
                "rate_scaled": transfer.rate_scaled,
            },
        )
        return transfer


def _people_on(transfer_id: uuid.UUID) -> People:
    def people() -> list[uuid.UUID]:
        row = find(FXConversionTransfer.objects.all(), transfer_id, WHAT)
        return [person for person in (row.initiated_by_id, row.approved_by_id) if person is not None]

    return people


def _held(caller: Caller, transfer_id: uuid.UUID, expected: VersionGuard) -> FXConversionTransfer:
    """The transfer and both its pools."""
    seen = find(FXConversionTransfer.objects.all(), transfer_id, WHAT)
    pools = _hold_pools((seen.source_pool_id, seen.dest_pool_id))
    transfer = lock_for_ledger(caller, FXConversionTransfer, transfer_id, WHAT)
    require_unmoved(seen, transfer, "initiated_by_id", "approved_by_id")
    expected.check(transfer.version)
    transfer.source_pool, transfer.dest_pool = pools[seen.source_pool_id], pools[seen.dest_pool_id]
    return transfer


def _require_quotes(caller: Caller, transfer: FXConversionTransfer) -> None:
    with caller.elevated():
        quotes = [transfer.rate_quote, transfer.functional_quote]
    for quote in quotes:
        if quote is not None and not quote.is_current(local_day(caller.now)):
            raise QuoteExpiredError(
                "The exchange rate of this transfer is more than three days old. Cancel it and start a new one."
            )


def _require_conditions_kept(caller: Caller, transfer: FXConversionTransfer) -> None:
    """More may have gone to overhead since the transfer was started."""
    with caller.elevated():
        require_conditions_kept(transfer.source_pool, transfer.dest_pool, transfer.source_debited_minor)


def _refuse_corrected(caller: Caller, transfer: FXConversionTransfer) -> None:
    """Settling is not refused for this: the bank may have sent the money already."""
    used = [quote for quote in (transfer.rate_quote_id, transfer.functional_quote_id) if quote is not None]
    with caller.elevated():
        if corrected_rates(used):
            raise QuoteCorrectedError()


def approve_fx_transfer(
    user: AppUser, transfer_id: uuid.UUID, *, expected: VersionGuard, now: datetime
) -> FXConversionTransfer:
    with writing(user, now, people=_people_on(transfer_id)) as caller:
        caller.authorize(Action.FINANCE_POOL_WITHDRAW_APPROVE)
        transfer = _held(caller, transfer_id, expected)
        fx.move_transfer(FxTransferStatus(transfer.status), FxTransferStatus.APPROVED)
        decision = caller.authorize(Action.FINANCE_POOL_WITHDRAW_APPROVE, disallow=[transfer.initiated_by_id])
        for pool in (transfer.source_pool, transfer.dest_pool):
            pool.require_active()
        _require_quotes(caller, transfer)
        _require_conditions_kept(caller, transfer)
        _refuse_corrected(caller, transfer)
        initiator = caller.colleague(transfer.initiated_by_id)
        require_still_trusted(initiator)
        require_independent(user, Action.FINANCE_POOL_WITHDRAW_APPROVE, initiator, Action.FINANCE_POOL_MANAGE, now=now)
        with caller.elevated():
            transfer.approve(user, now)
        caller.finish(decision, "finance.fxTransfer.approve", FX_TRANSFER, transfer.pk, {})
        return transfer


def cancel_fx_transfer(
    user: AppUser, transfer_id: uuid.UUID, reason: str, *, expected: VersionGuard, now: datetime
) -> FXConversionTransfer:
    """Stopping a transfer needs nobody's agreement: no money has moved."""
    with writing(user, now, people=_people_on(transfer_id)) as caller:
        decision = caller.authorize(Action.FINANCE_POOL_MANAGE)
        transfer = _held(caller, transfer_id, expected)
        before = transfer.status
        with caller.elevated():
            transfer.cancel(user, reason.strip(), now)
        caller.finish(decision, "finance.fxTransfer.cancel", FX_TRANSFER, transfer.pk, {"from_status": before})
        return transfer


def settle_fx_transfer(
    user: AppUser, transfer_id: uuid.UUID, *, expected: VersionGuard, now: datetime
) -> FXConversionTransfer:
    with writing(user, now, people=_people_on(transfer_id)) as caller:
        caller.authorize(Action.FINANCE_POOL_MANAGE)
        transfer = _held(caller, transfer_id, expected)
        fx.move_transfer(FxTransferStatus(transfer.status), FxTransferStatus.SETTLED)
        if transfer.approved_by_id is None:
            raise ConflictError("This transfer needs an approval before it is settled.")
        decision = caller.authorize(Action.FINANCE_POOL_MANAGE, disallow=[transfer.initiated_by_id])
        initiator, approver = (caller.colleague(one) for one in (transfer.initiated_by_id, transfer.approved_by_id))
        require_still_trusted(initiator)
        require_still_trusted(approver)
        refuse_own_appointee(user, initiator, Action.FINANCE_POOL_MANAGE, now=now)
        _require_quotes(caller, transfer)
        _require_conditions_kept(caller, transfer)
        settlement = transfer.settlement()
        transfer.source_pool.move(-transfer.source_debited_minor, now)
        transfer.dest_pool.move(transfer.settled_dest_minor, now)
        out, into = ledger.record_exchange(transfer, by=user, now=now)
        batch = journal.count_exchange(caller, settlement, out, into)
        with caller.elevated():
            transfer.settle(batch, user, now)
        caller.finish(
            decision,
            "finance.fxTransfer.settle",
            FX_TRANSFER,
            transfer.pk,
            {
                "entry_id": str(batch.pk),
                "transfer_group_id": str(out.transfer_group_id),
                "source_debited_minor": transfer.source_debited_minor,
                "settled_dest_minor": transfer.settled_dest_minor,
            },
        )
        return transfer

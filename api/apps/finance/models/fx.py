"""Exchange rates, wires between pools in two currencies, and what the money in each pool cost."""

from __future__ import annotations

import uuid
from collections.abc import Collection, Mapping
from datetime import date, datetime

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.finance.domain import fx
from apps.finance.domain.enums import FxTransferStatus
from apps.finance.domain.errors import InvalidTransitionError
from apps.finance.domain.fx import FUNCTIONAL_CURRENCY, MAX_FX_RATE_SCALED, MAX_QUOTE_SOURCE, Basis
from apps.finance.domain.rules import MAX_MINOR, MAX_REFERENCE, MAX_TEXT
from apps.finance.models.journals import JournalBatch
from apps.finance.models.movements import FundMovement
from apps.finance.models.pools import FundPool
from apps.identity.models import AppUser
from apps.platform.db.model_checks import choices, filled, one_of
from apps.platform.domain.money import Currency
from apps.platform.records import VersionedRecord


def _between(low: int, high: int, *names: str) -> Q:
    condition = Q()
    for name in names:
        condition &= Q(**{f"{name}__gte": low, f"{name}__lte": high})
    return condition


def _amounts(*names: str) -> Q:
    return _between(1, MAX_MINOR, *names)


def _filled_in(*names: str) -> Q:
    return Q(**{f"{name}__isnull": False for name in names})


def _left_out(*names: str) -> Q:
    return Q(**{f"{name}__isnull": True for name in names})


class FXRateQuote(VersionedRecord):
    """How much of the quote currency one unit of the base currency buys, from a day on.

    A rate waits for a second person when it has none before it, replaces one already in use, or is far from the one
    before it or from the last one that a second person approved."""

    base_currency = models.CharField(max_length=3, choices=choices(Currency))
    quote_currency = models.CharField(max_length=3, choices=choices(Currency))
    rate_scaled = models.BigIntegerField()
    effective_date = models.DateField()
    quote_source = models.CharField(max_length=MAX_QUOTE_SOURCE)
    prior_quote = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    prior_rate_scaled = models.BigIntegerField(null=True, blank=True)
    needs_approval = models.BooleanField()
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    rejected_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    rejected_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.CharField(max_length=MAX_TEXT, blank=True)

    USABLE = Q(needs_approval=False) | Q(approved_at__isnull=False)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=one_of("base_currency", Currency)
                & one_of("quote_currency", Currency)
                & ~Q(base_currency=F("quote_currency")),
                name="finance_fxquote_two_known_currencies",
            ),
            models.CheckConstraint(
                condition=_between(1, MAX_FX_RATE_SCALED, "rate_scaled"), name="finance_fxquote_rate_in_range"
            ),
            models.CheckConstraint(condition=filled("quote_source"), name="finance_fxquote_source_present"),
            models.CheckConstraint(
                condition=Q(prior_quote__isnull=True, prior_rate_scaled__isnull=True, needs_approval=True)
                | Q(prior_quote__isnull=False, prior_rate_scaled__isnull=False),
                name="finance_fxquote_first_needs_approval",
            ),
            models.CheckConstraint(
                condition=_left_out("approved_by", "approved_at")
                | (
                    _filled_in("approved_by", "approved_at") & Q(needs_approval=True) & ~Q(approved_by=F("recorded_by"))
                ),
                name="finance_fxquote_approved_by_another",
            ),
            models.CheckConstraint(
                condition=(_left_out("rejected_by", "rejected_at") & Q(rejection_reason=""))
                | (
                    _filled_in("rejected_by", "rejected_at")
                    & filled("rejection_reason")
                    & Q(needs_approval=True, approved_at__isnull=True)
                ),
                name="finance_fxquote_rejected_while_waiting",
            ),
        ]
        indexes = [
            models.Index(fields=["base_currency", "quote_currency", "-effective_date"], name="finance_fxquote_latest"),
            models.Index(fields=["-effective_date", "-created_at", "-id"], name="finance_fxquote_newest"),
        ]

    def __str__(self) -> str:
        return f"FXRateQuote {self.id}"

    @property
    def is_usable(self) -> bool:
        return not self.needs_approval or self.approved_at is not None

    def is_current(self, on: date) -> bool:
        return fx.quote_is_current(self.effective_date, on)

    def require_waiting(self) -> None:
        if self.is_usable:
            raise InvalidTransitionError("This exchange rate is already in use.")
        if self.rejected_at is not None:
            raise InvalidTransitionError(
                "This exchange rate was turned down. Record it again if it is right after all."
            )

    def approve(self, by: AppUser, now: datetime) -> None:
        self.approved_by = by
        self.approved_at = now
        self.save_revision(("approved_by", "approved_at"), now)

    def reject(self, by: AppUser, reason: str, now: datetime) -> None:
        self.rejected_by = by
        self.rejected_at = now
        self.rejection_reason = reason
        self.save_revision(("rejected_by", "rejected_at", "rejection_reason"), now)


class FXConversionTransfer(VersionedRecord):
    """A wire from a pool in one currency to a pool in another. One person fixes every figure, a second approves them,
    and somebody other than the first records that the money arrived."""

    source_pool = models.ForeignKey(FundPool, on_delete=models.PROTECT, related_name="exchanges_out")
    source_currency = models.CharField(max_length=3, choices=choices(Currency))
    dest_pool = models.ForeignKey(FundPool, on_delete=models.PROTECT, related_name="exchanges_in")
    dest_currency = models.CharField(max_length=3, choices=choices(Currency))
    rate_quote = models.ForeignKey(FXRateQuote, on_delete=models.PROTECT, related_name="+")
    rate_scaled = models.BigIntegerField()
    # What the source currency is worth in shillings, when neither pool holds shillings.
    functional_quote = models.ForeignKey(FXRateQuote, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    functional_rate_scaled = models.BigIntegerField(null=True, blank=True)
    source_debited_minor = models.BigIntegerField()
    source_wire_fee_minor = models.BigIntegerField(default=0)
    intermediary_fee_minor = models.BigIntegerField(default=0)
    net_converted_minor = models.BigIntegerField()
    gross_dest_minor = models.BigIntegerField()
    dest_receiving_fee_minor = models.BigIntegerField(default=0)
    settled_dest_minor = models.BigIntegerField()
    reference = models.CharField(max_length=MAX_REFERENCE, blank=True)
    status = models.CharField(
        max_length=16, choices=choices(FxTransferStatus), default=FxTransferStatus.INITIATED.value
    )
    initiated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    settled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    settled_at = models.DateTimeField(null=True, blank=True)
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=MAX_TEXT, blank=True)
    journal_batch = models.OneToOneField(
        JournalBatch, on_delete=models.PROTECT, null=True, blank=True, related_name="fx_transfer"
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=one_of("source_currency", Currency)
                & one_of("dest_currency", Currency)
                & one_of("status", FxTransferStatus)
                & ~Q(source_currency=F("dest_currency")),
                name="finance_fxtransfer_known_values",
            ),
            models.CheckConstraint(
                condition=_amounts(
                    "source_debited_minor", "net_converted_minor", "gross_dest_minor", "settled_dest_minor"
                )
                & _between(0, MAX_MINOR, "source_wire_fee_minor", "intermediary_fee_minor", "dest_receiving_fee_minor")
                & _between(1, MAX_FX_RATE_SCALED, "rate_scaled"),
                name="finance_fxtransfer_figures_in_range",
            ),
            models.CheckConstraint(
                condition=(
                    (Q(source_currency=FUNCTIONAL_CURRENCY.value) | Q(dest_currency=FUNCTIONAL_CURRENCY.value))
                    & _left_out("functional_quote", "functional_rate_scaled")
                )
                | (
                    ~Q(source_currency=FUNCTIONAL_CURRENCY.value)
                    & ~Q(dest_currency=FUNCTIONAL_CURRENCY.value)
                    & _filled_in("functional_quote", "functional_rate_scaled")
                    & _between(1, MAX_FX_RATE_SCALED, "functional_rate_scaled")
                ),
                name="finance_fxtransfer_values_the_source",
            ),
            models.CheckConstraint(
                condition=Q(approved_by__isnull=True) | ~Q(approved_by=F("initiated_by")),
                name="finance_fxtransfer_approved_by_another",
            ),
            models.CheckConstraint(
                condition=Q(settled_by__isnull=True) | ~Q(settled_by=F("initiated_by")),
                name="finance_fxtransfer_settled_by_another",
            ),
            models.CheckConstraint(
                condition=(
                    Q(status=FxTransferStatus.INITIATED.value, cancel_reason="")
                    & _left_out("approved_by", "approved_at", "settled_by", "settled_at")
                    & _left_out("cancelled_by", "cancelled_at", "journal_batch")
                )
                | (
                    Q(status=FxTransferStatus.APPROVED.value, cancel_reason="")
                    & _filled_in("approved_by", "approved_at")
                    & _left_out("settled_by", "settled_at", "cancelled_by", "cancelled_at", "journal_batch")
                )
                | (
                    Q(status=FxTransferStatus.SETTLED.value, cancel_reason="")
                    & _filled_in("approved_by", "approved_at", "settled_by", "settled_at", "journal_batch")
                    & _left_out("cancelled_by", "cancelled_at")
                )
                | (
                    Q(status=FxTransferStatus.CANCELLED.value)
                    & filled("cancel_reason")
                    & _filled_in("cancelled_by", "cancelled_at")
                    & _left_out("settled_by", "settled_at", "journal_batch")
                    & (_filled_in("approved_by", "approved_at") | _left_out("approved_by", "approved_at"))
                ),
                name="finance_fxtransfer_state_recorded",
            ),
        ]
        indexes = [
            models.Index(fields=["-created_at", "-id"], name="finance_fxtransfer_newest"),
            models.Index(fields=["source_pool", "-created_at"], name="finance_fxtransfer_by_source"),
            models.Index(fields=["dest_pool", "-created_at"], name="finance_fxtransfer_by_dest"),
        ]

    def __str__(self) -> str:
        return f"FXConversionTransfer {self.id}"

    def settlement(self) -> fx.Settlement:
        return fx.compute_fx_settlement(
            source=Currency(self.source_currency),
            dest=Currency(self.dest_currency),
            source_debited_minor=self.source_debited_minor,
            source_wire_fee_minor=self.source_wire_fee_minor,
            intermediary_fee_minor=self.intermediary_fee_minor,
            dest_receiving_fee_minor=self.dest_receiving_fee_minor,
            rate_scaled=self.rate_scaled,
            source_functional_rate_scaled=self.functional_rate_scaled,
        )

    def approve(self, by: AppUser, now: datetime) -> None:
        self.status = fx.move_transfer(FxTransferStatus(self.status), FxTransferStatus.APPROVED).value
        self.approved_by = by
        self.approved_at = now
        self.save_revision(("status", "approved_by", "approved_at"), now)

    def settle(self, batch: JournalBatch, by: AppUser, now: datetime) -> None:
        self.status = fx.move_transfer(FxTransferStatus(self.status), FxTransferStatus.SETTLED).value
        self.settled_by = by
        self.settled_at = now
        self.journal_batch = batch
        self.save_revision(("status", "settled_by", "settled_at", "journal_batch"), now)

    def cancel(self, by: AppUser, reason: str, now: datetime) -> None:
        self.status = fx.move_transfer(FxTransferStatus(self.status), FxTransferStatus.CANCELLED).value
        self.cancelled_by = by
        self.cancelled_at = now
        self.cancel_reason = reason
        self.save_revision(("status", "cancelled_by", "cancelled_at", "cancel_reason"), now)


_REMAINING = ("remaining_lot_minor", "remaining_origin_basis_minor", "remaining_functional_kes_minor")
_CHANGED_AT_ONCE = 200


class FXLot(models.Model):
    """Money that came into a pool at one moment, with what it cost in the currency it came from and in shillings.

    What is left of a pool's lots adds up to its balance. The oldest money is spent first."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    fund_pool = models.ForeignKey(FundPool, on_delete=models.PROTECT, related_name="lots")
    currency = models.CharField(max_length=3, choices=choices(Currency))
    origin_currency = models.CharField(max_length=3, choices=choices(Currency))
    # The movement that brought the money. A pool's first lot has none when the pool held money before it had lots.
    movement = models.OneToOneField(
        FundMovement, on_delete=models.PROTECT, null=True, blank=True, related_name="opened_lot"
    )
    acquired_on = models.DateField()
    acquired_at = models.DateTimeField(default=timezone.now, editable=False)
    acquired_lot_minor = models.BigIntegerField()
    acquired_origin_basis_minor = models.BigIntegerField()
    acquired_functional_kes_minor = models.BigIntegerField()
    remaining_lot_minor = models.BigIntegerField()
    remaining_origin_basis_minor = models.BigIntegerField()
    remaining_functional_kes_minor = models.BigIntegerField()

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=one_of("currency", Currency) & one_of("origin_currency", Currency),
                name="finance_fxlot_known_currencies",
            ),
            models.CheckConstraint(
                condition=_amounts(
                    "acquired_lot_minor", "acquired_origin_basis_minor", "acquired_functional_kes_minor"
                ),
                name="finance_fxlot_acquired_in_range",
            ),
            models.CheckConstraint(
                condition=Q(remaining_lot_minor__lte=F("acquired_lot_minor"))
                & Q(remaining_origin_basis_minor__lte=F("acquired_origin_basis_minor"))
                & Q(remaining_functional_kes_minor__lte=F("acquired_functional_kes_minor")),
                name="finance_fxlot_remaining_within_acquired",
            ),
            models.CheckConstraint(
                # A refund of a few cents may bring none of the cost back, so money in a lot can cost nothing.
                condition=Q(**dict.fromkeys(_REMAINING, 0))
                | Q(
                    remaining_lot_minor__gt=0,
                    remaining_origin_basis_minor__gte=0,
                    remaining_functional_kes_minor__gte=0,
                ),
                name="finance_fxlot_basis_leaves_with_the_money",
            ),
            models.CheckConstraint(
                condition=~Q(origin_currency=F("currency"))
                | Q(
                    acquired_origin_basis_minor=F("acquired_lot_minor"),
                    remaining_origin_basis_minor=F("remaining_lot_minor"),
                ),
                name="finance_fxlot_own_currency_costs_itself",
            ),
            models.CheckConstraint(
                condition=~Q(currency=FUNCTIONAL_CURRENCY.value)
                | Q(
                    acquired_functional_kes_minor=F("acquired_lot_minor"),
                    remaining_functional_kes_minor=F("remaining_lot_minor"),
                ),
                name="finance_fxlot_shillings_are_worth_themselves",
            ),
            models.UniqueConstraint(
                fields=["fund_pool"], condition=Q(movement__isnull=True), name="finance_fxlot_one_opening_lot"
            ),
        ]
        indexes = [
            models.Index(
                fields=["fund_pool", "acquired_on", "acquired_at", "id"],
                condition=Q(remaining_lot_minor__gt=0),
                name="idx_finance_fxlot_fifo_open",
            ),
            models.Index(fields=["fund_pool", "-acquired_on", "-acquired_at", "-id"], name="finance_fxlot_newest"),
        ]

    def __str__(self) -> str:
        return f"FXLot {self.id}"

    @property
    def remaining(self) -> Basis:
        return Basis(self.remaining_lot_minor, self.remaining_origin_basis_minor, self.remaining_functional_kes_minor)

    @classmethod
    def use_up(cls, lot_ids: Collection[uuid.UUID]) -> None:
        """The caller holds the rows' locks and records where the money went."""
        cls.objects.filter(pk__in=lot_ids).update(**dict.fromkeys(_REMAINING, 0))

    @classmethod
    def keep(cls, left: Mapping[FXLot, Basis]) -> None:
        """The caller holds the rows' locks and records where the difference went."""
        for lot, basis in left.items():
            lot.remaining_lot_minor = basis.lot_minor
            lot.remaining_origin_basis_minor = basis.origin_minor
            lot.remaining_functional_kes_minor = basis.functional_minor
        FXLot.objects.bulk_update(left, _REMAINING, batch_size=_CHANGED_AT_ONCE)


class FXLotConsumption(models.Model):
    """What one payment took out of one lot. Written once and never changed."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    lot = models.ForeignKey(FXLot, on_delete=models.PROTECT, related_name="consumptions")
    # The pool's leg of the payment.
    movement = models.ForeignKey(FundMovement, on_delete=models.PROTECT, related_name="lot_consumptions")
    position = models.PositiveIntegerField()
    lot_minor = models.BigIntegerField()
    origin_basis_minor = models.BigIntegerField()
    functional_kes_minor = models.BigIntegerField()
    recorded_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["movement", "position"], name="finance_fxconsumption_unique_position"),
            models.UniqueConstraint(fields=["movement", "lot"], name="finance_fxconsumption_one_per_lot"),
            models.CheckConstraint(
                condition=_amounts("lot_minor") & _between(0, MAX_MINOR, "origin_basis_minor", "functional_kes_minor"),
                name="finance_fxconsumption_in_range",
            ),
        ]

    def __str__(self) -> str:
        return f"FXLotConsumption {self.id}"

    @property
    def taken(self) -> Basis:
        return Basis(self.lot_minor, self.origin_basis_minor, self.functional_kes_minor)


class FXLotRestoration(models.Model):
    """What one refund put back into the lot a payment had taken it from. Written once and never changed."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    consumption = models.ForeignKey(FXLotConsumption, on_delete=models.PROTECT, related_name="restorations")
    # The pool's leg of the refund.
    movement = models.ForeignKey(FundMovement, on_delete=models.PROTECT, related_name="lot_restorations")
    position = models.PositiveIntegerField()
    lot_minor = models.BigIntegerField()
    origin_basis_minor = models.BigIntegerField()
    functional_kes_minor = models.BigIntegerField()
    recorded_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["movement", "position"], name="finance_fxrestoration_unique_position"),
            models.UniqueConstraint(fields=["movement", "consumption"], name="finance_fxrestoration_one_per_draw"),
            models.CheckConstraint(
                condition=_amounts("lot_minor") & _between(0, MAX_MINOR, "origin_basis_minor", "functional_kes_minor"),
                name="finance_fxrestoration_in_range",
            ),
        ]

    def __str__(self) -> str:
        return f"FXLotRestoration {self.id}"

    @property
    def restored(self) -> Basis:
        return Basis(self.lot_minor, self.origin_basis_minor, self.functional_kes_minor)

from __future__ import annotations

import uuid
from datetime import datetime

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.finance.domain.errors import InvalidTransitionError
from apps.finance.domain.ledger import (
    FUNCTIONAL_CURRENCY,
    FX_RATE_SCALE,
    MAX_FX_RATE_SCALED,
    MAX_LINES,
    MIN_LINES,
    POOL_KINDS,
    JournalSourceKind,
    LedgerCurrency,
    Line,
    VoucherStatus,
)
from apps.finance.domain.rules import MAX_MINOR, MAX_TEXT
from apps.finance.models.accounts import ChartOfAccount
from apps.finance.models.budgets import FinancialRecord
from apps.finance.models.movements import FundMovement
from apps.finance.models.periods import FiscalPeriod
from apps.identity.domain.roles import ScopeType
from apps.identity.models import AppUser
from apps.platform.db.model_checks import choices, filled, one_of
from apps.platform.records import MAX_REASON, VersionedRecord

_POOL_KINDS = sorted(kind.value for kind in POOL_KINDS)
_RECORD, _REVERSAL = JournalSourceKind.EVENT_RECORD.value, JournalSourceKind.REVERSAL.value


def _debit_or_credit(debit: str, credit: str) -> Q:
    return Q(**{f"{debit}__gt": 0, f"{debit}__lte": MAX_MINOR, credit: 0}) | Q(
        **{debit: 0, f"{credit}__gt": 0, f"{credit}__lte": MAX_MINOR}
    )


class CommitteeAttribution(models.Model):
    """Whose money an entry is about, when it is one committee's. The database ties the pair to the registry of
    scopes, so an id of an event can never stand in for a committee."""

    committee_id = models.UUIDField(null=True, blank=True)
    # NULL beside a NULL committee, so the composite key skips entries of the whole organization.
    committee_scope_kind = models.CharField(max_length=32, null=True, blank=True, editable=False)  # noqa: DJ001
    is_safeguarding_sealed = models.BooleanField(default=False)

    class Meta:
        abstract = True


def names_a_committee_or_none(name: str) -> models.CheckConstraint:
    return models.CheckConstraint(
        condition=Q(committee_id__isnull=True, committee_scope_kind__isnull=True)
        | Q(committee_id__isnull=False, committee_scope_kind=ScopeType.COMMITTEE.value),
        name=name,
    )


class ManualJournalVoucher(CommitteeAttribution, VersionedRecord):
    """An entry a person writes. Another person approves it, and only then does it reach the ledger.

    One that reverses an entry has no lines of its own: they are the entry's, swapped, whenever it is approved."""

    description = models.CharField(max_length=MAX_TEXT)
    # Empty on a reversal, whose period is settled when it is approved.
    fiscal_period = models.ForeignKey(
        FiscalPeriod, on_delete=models.PROTECT, null=True, blank=True, related_name="vouchers"
    )
    accounting_date = models.DateField(null=True, blank=True)
    reverses_batch = models.ForeignKey(
        "JournalBatch", on_delete=models.PROTECT, null=True, blank=True, related_name="reversal_vouchers"
    )
    status = models.CharField(max_length=20, choices=choices(VoucherStatus), default=VoucherStatus.DRAFT.value)
    prepared_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    submitted_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=MAX_REASON, blank=True)

    class Meta:
        constraints = [
            names_a_committee_or_none("finance_voucher_names_a_committee"),
            models.CheckConstraint(condition=one_of("status", VoucherStatus), name="finance_voucher_known_status"),
            models.CheckConstraint(condition=filled("description"), name="finance_voucher_description_present"),
            models.CheckConstraint(
                condition=Q(approved_by__isnull=True) | ~Q(approved_by=F("prepared_by")),
                name="finance_voucher_approved_by_another",
            ),
            models.CheckConstraint(
                condition=Q(reverses_batch__isnull=True, fiscal_period__isnull=False, accounting_date__isnull=False)
                | Q(reverses_batch__isnull=False, fiscal_period__isnull=True, accounting_date__isnull=True),
                name="finance_voucher_dated_or_reversing",
            ),
            models.CheckConstraint(
                condition=Q(status=VoucherStatus.DRAFT.value, submitted_at__isnull=True, approved_at__isnull=True)
                | Q(status=VoucherStatus.PENDING_APPROVAL.value, submitted_at__isnull=False, approved_at__isnull=True)
                | Q(status=VoucherStatus.POSTED.value, submitted_at__isnull=False, approved_at__isnull=False)
                | Q(status=VoucherStatus.CANCELLED.value, approved_at__isnull=True),
                name="finance_voucher_approval_recorded",
            ),
            models.CheckConstraint(
                condition=Q(approved_by__isnull=True, approved_at__isnull=True)
                | Q(approved_by__isnull=False, approved_at__isnull=False),
                name="finance_voucher_approver_recorded",
            ),
            models.CheckConstraint(
                condition=(
                    Q(status=VoucherStatus.CANCELLED.value, cancelled_by__isnull=False, cancelled_at__isnull=False)
                    & filled("cancel_reason")
                )
                | (
                    ~Q(status=VoucherStatus.CANCELLED.value)
                    & Q(cancelled_by__isnull=True, cancelled_at__isnull=True, cancel_reason="")
                ),
                name="finance_voucher_cancellation_recorded",
            ),
            models.UniqueConstraint(
                fields=["reverses_batch"],
                condition=~Q(status=VoucherStatus.CANCELLED.value),
                name="finance_voucher_one_reversal_per_entry",
            ),
        ]
        indexes = [models.Index(fields=["-created_at", "-id"], name="finance_voucher_newest")]

    def __str__(self) -> str:
        return f"ManualJournalVoucher {self.id}"

    def require(self, *statuses: VoucherStatus) -> None:
        if self.status in {status.value for status in statuses}:
            return
        raise InvalidTransitionError(f"This voucher is {self.status.replace('_', ' ').lower()}.")

    def submit(self, now: datetime) -> None:
        self.require(VoucherStatus.DRAFT)
        self.status = VoucherStatus.PENDING_APPROVAL.value
        self.submitted_at = now
        self.save_revision(("status", "submitted_at"), now)

    def approve(self, by: AppUser, now: datetime) -> None:
        self.require(VoucherStatus.PENDING_APPROVAL)
        self.status = VoucherStatus.POSTED.value
        self.approved_by = by
        self.approved_at = now
        self.save_revision(("status", "approved_by", "approved_at"), now)

    def cancel(self, by: AppUser, reason: str, now: datetime) -> None:
        self.require(VoucherStatus.DRAFT, VoucherStatus.PENDING_APPROVAL)
        self.status = VoucherStatus.CANCELLED.value
        self.cancelled_by = by
        self.cancelled_at = now
        self.cancel_reason = reason
        self.save_revision(("status", "cancelled_by", "cancelled_at", "cancel_reason"), now)


class ManualJournalVoucherLine(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    voucher = models.ForeignKey(ManualJournalVoucher, on_delete=models.CASCADE, related_name="lines")
    position = models.PositiveSmallIntegerField()
    account = models.ForeignKey(ChartOfAccount, on_delete=models.PROTECT, related_name="+")
    currency = models.CharField(max_length=3, choices=choices(LedgerCurrency))
    debit_minor = models.BigIntegerField(default=0)
    credit_minor = models.BigIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["voucher", "position"], name="finance_voucherline_unique_position"),
            models.CheckConstraint(
                condition=_debit_or_credit("debit_minor", "credit_minor"), name="finance_voucherline_debit_or_credit"
            ),
            models.CheckConstraint(
                condition=one_of("currency", LedgerCurrency), name="finance_voucherline_known_currency"
            ),
        ]

    def __str__(self) -> str:
        return f"ManualJournalVoucherLine {self.id}"

    def facts(self) -> Line:
        return Line(self.account.code, LedgerCurrency(self.currency), self.debit_minor, self.credit_minor)


class JournalBatch(CommitteeAttribution):
    """One balanced entry of the general ledger, written once and never changed. A mistake is undone by a second
    entry that names the first.

    A payment or income on an event can be corrected, so it may be posted more than once: its first entry names the
    record, and each later one names that first entry as its origin."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    source_kind = models.CharField(max_length=32, choices=choices(JournalSourceKind))
    description = models.CharField(max_length=MAX_TEXT)
    fiscal_period = models.ForeignKey(FiscalPeriod, on_delete=models.PROTECT, related_name="batches")
    accounting_date = models.DateField()
    # Compared with the lines at commit, so none can be added to an entry that is already in the ledger.
    line_count = models.PositiveSmallIntegerField()
    reverses_batch = models.OneToOneField(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="reversed_by"
    )
    source_movement = models.OneToOneField(
        FundMovement, on_delete=models.PROTECT, null=True, blank=True, related_name="journal_batch"
    )
    source_financial_record = models.OneToOneField(
        FinancialRecord, on_delete=models.PROTECT, null=True, blank=True, related_name="journal_batch"
    )
    origin_batch = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="later_batches"
    )
    voucher = models.OneToOneField(
        ManualJournalVoucher, on_delete=models.PROTECT, null=True, blank=True, related_name="batch"
    )
    posted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    posted_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        constraints = [
            names_a_committee_or_none("finance_batch_names_a_committee"),
            models.CheckConstraint(
                condition=one_of("source_kind", JournalSourceKind), name="finance_batch_known_source"
            ),
            models.CheckConstraint(condition=filled("description"), name="finance_batch_description_present"),
            models.CheckConstraint(
                condition=Q(line_count__gte=MIN_LINES, line_count__lte=MAX_LINES), name="finance_batch_has_lines"
            ),
            models.CheckConstraint(
                condition=(
                    Q(source_kind=JournalSourceKind.REVERSAL.value, reverses_batch__isnull=False)
                    & Q(source_movement__isnull=True, source_financial_record__isnull=True, origin_batch__isnull=True)
                )
                | (~Q(source_kind=JournalSourceKind.REVERSAL.value) & Q(reverses_batch__isnull=True)),
                name="finance_batch_reversal_names_its_entry",
            ),
            models.CheckConstraint(
                condition=(
                    Q(source_kind=JournalSourceKind.EVENT_RECORD.value, source_movement__isnull=True)
                    & (
                        Q(source_financial_record__isnull=False, origin_batch__isnull=True)
                        | Q(source_financial_record__isnull=True, origin_batch__isnull=False)
                    )
                )
                | (
                    ~Q(source_kind=JournalSourceKind.EVENT_RECORD.value)
                    & Q(source_financial_record__isnull=True, origin_batch__isnull=True)
                ),
                name="finance_batch_record_names_its_source",
            ),
            models.CheckConstraint(
                condition=Q(source_kind__in=_POOL_KINDS, source_movement__isnull=False, voucher__isnull=True)
                | Q(source_kind=_RECORD, source_movement__isnull=True, voucher__isnull=True)
                | Q(source_kind=_REVERSAL, source_movement__isnull=True)
                | (
                    ~Q(source_kind__in=[*_POOL_KINDS, _RECORD, _REVERSAL])
                    & Q(source_movement__isnull=True, voucher__isnull=False)
                ),
                name="finance_batch_names_what_it_follows",
            ),
        ]
        indexes = [
            models.Index(fields=["-accounting_date", "-posted_at", "-id"], name="finance_batch_newest"),
            models.Index(fields=["committee_id", "-accounting_date"], name="finance_batch_by_committee"),
        ]

    def __str__(self) -> str:
        return f"JournalBatch {self.id}"


class JournalLine(models.Model):
    """One side of an entry, with its worth in the functional currency at the rate it was posted at."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    batch = models.ForeignKey(JournalBatch, on_delete=models.PROTECT, related_name="lines")
    position = models.PositiveSmallIntegerField()
    account = models.ForeignKey(ChartOfAccount, on_delete=models.PROTECT, related_name="lines")
    currency = models.CharField(max_length=3, choices=choices(LedgerCurrency))
    debit_minor = models.BigIntegerField(default=0)
    credit_minor = models.BigIntegerField(default=0)
    functional_debit_minor = models.BigIntegerField(default=0)
    functional_credit_minor = models.BigIntegerField(default=0)
    fx_rate_scaled = models.BigIntegerField(default=FX_RATE_SCALE)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["batch", "position"], name="finance_journalline_unique_position"),
            models.CheckConstraint(
                condition=one_of("currency", LedgerCurrency), name="finance_journalline_known_currency"
            ),
            models.CheckConstraint(
                condition=_debit_or_credit("debit_minor", "credit_minor"), name="finance_journalline_debit_or_credit"
            ),
            models.CheckConstraint(
                condition=_debit_or_credit("functional_debit_minor", "functional_credit_minor"),
                name="finance_journalline_worth_debit_or_credit",
            ),
            models.CheckConstraint(
                condition=Q(debit_minor__gt=0, functional_debit_minor__gt=0)
                | Q(credit_minor__gt=0, functional_credit_minor__gt=0),
                name="finance_journalline_worth_on_the_same_side",
            ),
            models.CheckConstraint(
                condition=Q(fx_rate_scaled__gt=0, fx_rate_scaled__lte=MAX_FX_RATE_SCALED),
                name="finance_journalline_rate_in_range",
            ),
            models.CheckConstraint(
                condition=~Q(currency=FUNCTIONAL_CURRENCY.value)
                | Q(
                    fx_rate_scaled=FX_RATE_SCALE,
                    functional_debit_minor=F("debit_minor"),
                    functional_credit_minor=F("credit_minor"),
                ),
                name="finance_journalline_functional_is_itself",
            ),
        ]

    def __str__(self) -> str:
        return f"JournalLine {self.id}"

    def facts(self) -> Line:
        return Line(
            self.account.code,
            LedgerCurrency(self.currency),
            self.debit_minor,
            self.credit_minor,
            self.functional_debit_minor,
            self.functional_credit_minor,
            self.fx_rate_scaled,
        )

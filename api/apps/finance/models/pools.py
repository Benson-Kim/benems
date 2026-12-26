from __future__ import annotations

from datetime import datetime

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Trim, Upper

from apps.finance.domain import rules
from apps.finance.domain.enums import WithdrawalStatus
from apps.identity.models import AppUser
from apps.platform.db.model_checks import choices, filled, one_of
from apps.platform.domain.money import Currency
from apps.platform.records import ArchivableRecord, VersionedRecord, archive_state_is_consistent

_UNDECIDED = Q(approved_by__isnull=True, approved_at__isnull=True)
_DECIDED = Q(approved_by__isnull=False, approved_at__isnull=False)
_UNPAID = Q(executed_by__isnull=True, executed_at__isnull=True)
_PAID = Q(executed_by__isnull=False, executed_at__isnull=False)


class FundPool(ArchivableRecord):
    """Money the organization holds in one currency. The balance is what its movements add up to, which the
    database checks at every commit."""

    code = models.CharField(max_length=rules.MAX_POOL_CODE)
    name = models.CharField(max_length=rules.MAX_POOL_NAME)
    currency = models.CharField(max_length=3, choices=choices(Currency))
    balance_minor = models.BigIntegerField(default=0)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["code"], name="finance_pool_unique_code"),
            models.UniqueConstraint(fields=["id", "currency"], name="finance_pool_id_currency"),
            models.CheckConstraint(
                condition=filled("code") & Q(code=Upper(Trim("code"))), name="finance_pool_code_upper_and_trimmed"
            ),
            models.CheckConstraint(condition=filled("name"), name="finance_pool_name_present"),
            models.CheckConstraint(condition=one_of("currency", Currency), name="finance_pool_known_currency"),
            models.CheckConstraint(
                condition=Q(balance_minor__gte=0, balance_minor__lte=rules.MAX_MINOR),
                name="finance_pool_balance_in_range",
            ),
            models.CheckConstraint(
                condition=Q(archived_at__isnull=True) | Q(balance_minor=0), name="finance_pool_archived_is_empty"
            ),
            archive_state_is_consistent("finance_pool_archive_state"),
        ]

    def __str__(self) -> str:
        return f"FundPool {self.id}"

    def move(self, delta_minor: int, now: datetime) -> None:
        """Add or take money. The caller holds the row's lock and records the matching movement."""
        self.require_active()
        self.balance_minor = rules.balance_after(self.balance_minor, delta_minor)
        self.save_revision(("balance_minor",), now)


class FundPoolWithdrawal(VersionedRecord):
    """Money asked out of a pool: one person asks, a second decides and a third pays it out."""

    fund_pool = models.ForeignKey(FundPool, on_delete=models.PROTECT, related_name="withdrawals")
    currency = models.CharField(max_length=3, choices=choices(Currency))
    amount_minor = models.BigIntegerField()
    purpose = models.CharField(max_length=rules.MAX_TEXT)
    reference = models.CharField(max_length=rules.MAX_REFERENCE, blank=True)
    status = models.CharField(max_length=16, choices=choices(WithdrawalStatus), default=WithdrawalStatus.PENDING.value)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    # Whoever decided it, whichever way.
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.CharField(max_length=rules.MAX_TEXT, blank=True)
    executed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    executed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(amount_minor__gt=0, amount_minor__lte=rules.MAX_MINOR),
                name="finance_withdrawal_amount_in_range",
            ),
            models.CheckConstraint(
                condition=one_of("currency", Currency) & one_of("status", WithdrawalStatus),
                name="finance_withdrawal_known_values",
            ),
            models.CheckConstraint(condition=filled("purpose"), name="finance_withdrawal_purpose_present"),
            models.CheckConstraint(
                condition=Q(approved_by__isnull=True) | ~Q(approved_by=F("requested_by")),
                name="finance_withdrawal_decided_by_another",
            ),
            models.CheckConstraint(
                condition=Q(executed_by__isnull=True)
                | (~Q(executed_by=F("approved_by")) & ~Q(executed_by=F("requested_by"))),
                name="finance_withdrawal_paid_by_a_third",
            ),
            models.CheckConstraint(
                condition=(Q(status=WithdrawalStatus.PENDING.value) & _UNDECIDED & _UNPAID)
                | (Q(status=WithdrawalStatus.APPROVED.value) & _DECIDED & _UNPAID)
                | (Q(status=WithdrawalStatus.REJECTED.value) & _DECIDED & _UNPAID & filled("decision_note"))
                | (Q(status=WithdrawalStatus.EXECUTED.value) & _DECIDED & _PAID)
                | (Q(status=WithdrawalStatus.CANCELLED.value) & (_DECIDED | _UNDECIDED) & _UNPAID),
                name="finance_withdrawal_state_recorded",
            ),
        ]
        indexes = [models.Index(fields=["fund_pool", "-created_at", "-id"], name="finance_withdrawal_by_pool")]

    def __str__(self) -> str:
        return f"FundPoolWithdrawal {self.id}"

    def decide(self, target: WithdrawalStatus, by: AppUser, note: str, now: datetime) -> None:
        self.status = rules.move_withdrawal(WithdrawalStatus(self.status), target).value
        self.approved_by = by
        self.approved_at = now
        self.decision_note = note
        self.save_revision(("status", "approved_by", "approved_at", "decision_note"), now)

    def pay_out(self, by: AppUser, now: datetime) -> None:
        self.status = rules.move_withdrawal(WithdrawalStatus(self.status), WithdrawalStatus.EXECUTED).value
        self.executed_by = by
        self.executed_at = now
        self.save_revision(("status", "executed_by", "executed_at"), now)

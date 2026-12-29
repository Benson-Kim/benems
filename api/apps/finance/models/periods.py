from __future__ import annotations

from datetime import datetime

from django.conf import settings
from django.db import models
from django.db.models import F, Q

from apps.finance.domain import periods as rules
from apps.finance.domain.periods import FiscalPeriodStatus
from apps.finance.domain.rules import MAX_TEXT
from apps.identity.models import AppUser
from apps.platform.db.model_checks import choices, filled, one_of
from apps.platform.records import VersionedRecord

_ASKED = Q(close_requested_by__isnull=False, close_requested_at__isnull=False)
_NOT_ASKED = Q(close_requested_by__isnull=True, close_requested_at__isnull=True)
_CLOSED = Q(hard_closed_by__isnull=False, hard_closed_at__isnull=False)
_NOT_CLOSED = Q(hard_closed_by__isnull=True, hard_closed_at__isnull=True)


class FiscalYear(VersionedRecord):
    """Twelve whole months that the accounts are reported for. No two years share a day."""

    name = models.CharField(max_length=32)
    starts_on = models.DateField()
    ends_on = models.DateField()
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["name"], name="finance_year_unique_name"),
            models.CheckConstraint(condition=filled("name"), name="finance_year_name_present"),
            models.CheckConstraint(condition=Q(ends_on__gt=F("starts_on")), name="finance_year_ends_after_it_starts"),
        ]

    def __str__(self) -> str:
        return f"FiscalYear {self.id}"


class FiscalPeriod(VersionedRecord):
    fiscal_year = models.ForeignKey(FiscalYear, on_delete=models.PROTECT, related_name="periods")
    number = models.PositiveSmallIntegerField()
    starts_on = models.DateField()
    ends_on = models.DateField()
    status = models.CharField(max_length=16, choices=choices(FiscalPeriodStatus), default=FiscalPeriodStatus.OPEN.value)
    # When it last stopped taking daily entries. A request to open it again counts only if made after this.
    soft_closed_at = models.DateTimeField(null=True, blank=True)
    soft_closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    close_requested_at = models.DateTimeField(null=True, blank=True)
    close_requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    hard_closed_at = models.DateTimeField(null=True, blank=True)
    hard_closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    reopen_expires_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["fiscal_year", "number"], name="finance_period_unique_number"),
            models.CheckConstraint(
                condition=Q(number__gte=1, number__lte=rules.ADJUSTMENT_PERIOD), name="finance_period_number_in_range"
            ),
            models.CheckConstraint(
                condition=Q(ends_on__gte=F("starts_on")), name="finance_period_ends_after_it_starts"
            ),
            models.CheckConstraint(condition=one_of("status", FiscalPeriodStatus), name="finance_period_known_status"),
            models.CheckConstraint(
                condition=(Q(status=FiscalPeriodStatus.HARD_CLOSED.value) & _ASKED & _CLOSED)
                | (Q(status=FiscalPeriodStatus.SOFT_CLOSE.value) & (_ASKED | _NOT_ASKED) & _NOT_CLOSED)
                | (Q(status=FiscalPeriodStatus.OPEN.value) & _NOT_ASKED & _NOT_CLOSED),
                name="finance_period_close_recorded",
            ),
            models.CheckConstraint(
                condition=Q(hard_closed_by__isnull=True) | ~Q(hard_closed_by=F("close_requested_by")),
                name="finance_period_closed_by_two_people",
            ),
            models.CheckConstraint(
                condition=Q(status=FiscalPeriodStatus.OPEN.value) | Q(reopen_expires_at__isnull=True),
                name="finance_period_only_open_ones_expire",
            ),
        ]
        indexes = [models.Index(fields=["starts_on", "number"], name="finance_period_by_date")]

    def __str__(self) -> str:
        return f"FiscalPeriod {self.id}"

    def facts(self) -> rules.Period:
        return rules.Period(
            self.pk,
            self.number,
            self.starts_on,
            self.ends_on,
            FiscalPeriodStatus(self.status),
            self.reopen_expires_at,
        )

    def soft_close(self, by: AppUser, now: datetime) -> None:
        self.status = rules.close_to(FiscalPeriodStatus(self.status), FiscalPeriodStatus.SOFT_CLOSE).value
        self.soft_closed_by = by
        self.soft_closed_at = now
        self.reopen_expires_at = None
        self.save_revision(("status", "soft_closed_by", "soft_closed_at", "reopen_expires_at"), now)

    def ask_to_close(self, by: AppUser, now: datetime) -> None:
        """A second request takes the place of the first, so someone who has left never blocks the close."""
        rules.close_to(FiscalPeriodStatus(self.status), FiscalPeriodStatus.HARD_CLOSED)
        self.close_requested_by = by
        self.close_requested_at = now
        self.save_revision(("close_requested_by", "close_requested_at"), now)

    def hard_close(self, by: AppUser, now: datetime) -> None:
        self.status = rules.close_to(FiscalPeriodStatus(self.status), FiscalPeriodStatus.HARD_CLOSED).value
        self.hard_closed_by = by
        self.hard_closed_at = now
        self.save_revision(("status", "hard_closed_by", "hard_closed_at"), now)

    def reopen(self, until: datetime, now: datetime) -> None:
        rules.check_reopenable(FiscalPeriodStatus(self.status))
        self.status = FiscalPeriodStatus.OPEN.value
        self.reopen_expires_at = until
        self.close_requested_by = self.close_requested_at = None
        self.hard_closed_by = self.hard_closed_at = None
        self.save_revision(
            (
                "status",
                "reopen_expires_at",
                "close_requested_by",
                "close_requested_at",
                "hard_closed_by",
                "hard_closed_at",
            ),
            now,
        )


class FiscalPeriodReopenApproval(VersionedRecord):
    """One person asks to open a closed period for some hours, and another allows it."""

    fiscal_period = models.ForeignKey(FiscalPeriod, on_delete=models.PROTECT, related_name="reopen_approvals")
    reason = models.CharField(max_length=MAX_TEXT)
    hours = models.PositiveSmallIntegerField(default=rules.DEFAULT_REOPEN_HOURS)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=filled("reason"), name="finance_reopen_reason_present"),
            models.CheckConstraint(
                condition=Q(hours__gte=1, hours__lte=rules.MAX_REOPEN_HOURS), name="finance_reopen_hours_in_range"
            ),
            models.CheckConstraint(
                condition=Q(approved_by__isnull=True) | ~Q(approved_by=F("requested_by")),
                name="finance_reopen_allowed_by_another",
            ),
            models.CheckConstraint(
                condition=Q(approved_by__isnull=True, approved_at__isnull=True, expires_at__isnull=True)
                | Q(approved_by__isnull=False, approved_at__isnull=False, expires_at__isnull=False),
                name="finance_reopen_approval_recorded",
            ),
        ]
        indexes = [models.Index(fields=["fiscal_period", "-created_at"], name="finance_reopen_by_period")]

    def __str__(self) -> str:
        return f"FiscalPeriodReopenApproval {self.id}"

    def approve(self, by: AppUser, now: datetime) -> datetime:
        until = rules.reopen_until(now, self.hours)
        self.approved_by = by
        self.approved_at = now
        self.expires_at = until
        self.save_revision(("approved_by", "approved_at", "expires_at"), now)
        return until

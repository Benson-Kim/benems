"""Exchange rates: one person records what a source published, and a second approves a rate that stands out."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime

from django.db import connection

from apps.finance.domain import fx
from apps.finance.domain.rules import local_day
from apps.finance.models import FXRateQuote
from apps.finance.services.context import FX_QUOTE, find, lock_for_ledger, writing
from apps.finance.services.rates import last_reviewed_rate, latest_quote
from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.identity.services.custody import require_independent, require_still_trusted
from apps.platform.domain.errors import ValidationError
from apps.platform.domain.money import Currency
from apps.platform.records import VersionGuard

WHAT = "Exchange rate"


@dataclass(frozen=True, slots=True)
class QuoteDetails:
    base: Currency
    quote: Currency
    rate_scaled: int
    effective_date: date
    source: str

    def check(self, now: datetime) -> None:
        if self.base == self.quote:
            raise ValidationError("Choose two different currencies.")
        fx.check_rate(self.rate_scaled)
        if self.effective_date > local_day(now):
            raise ValidationError("A rate cannot be recorded before its day.")


def hold_pair(base: str, quote: str) -> None:
    """Nobody else records or approves a rate of this pair until this work commits."""
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            # The key that the guard on the table takes, so whoever waits here compares with the rate then in use.
            key = f"finance:exchange-rate:{base}{quote}"
            cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", [key])


def record_quote(user: AppUser, details: QuoteDetails, *, now: datetime) -> FXRateQuote:
    details.check(now)
    with writing(user, now) as caller:
        decision = caller.authorize(Action.FINANCE_POOL_MANAGE)
        with caller.elevated():
            hold_pair(details.base, details.quote)
            prior = latest_quote(details.base, details.quote)
            prior_rate = prior.rate_scaled if prior else None
            replaces = prior is not None and details.effective_date <= prior.effective_date
            # Against the last reviewed rate as well, or small steps on many days would add up unseen.
            compared = (prior_rate, last_reviewed_rate(details.base, details.quote))
            distant = any(fx.needs_second_person(rate, details.rate_scaled) for rate in compared)
            quote = FXRateQuote.objects.create(
                base_currency=details.base.value,
                quote_currency=details.quote.value,
                rate_scaled=details.rate_scaled,
                effective_date=details.effective_date,
                quote_source=details.source.strip(),
                prior_quote=prior,
                prior_rate_scaled=prior_rate,
                needs_approval=replaces or distant,
                recorded_by=user,
                created_at=now,
                updated_at=now,
            )
        caller.finish(
            decision,
            "finance.fxQuote.record",
            FX_QUOTE,
            quote.pk,
            {
                "pair": f"{details.base}/{details.quote}",
                "rate_scaled": details.rate_scaled,
                "effective_date": details.effective_date.isoformat(),
                "needs_approval": quote.needs_approval,
            },
        )
        return quote


def approve_quote(user: AppUser, quote_id: uuid.UUID, *, expected: VersionGuard, now: datetime) -> FXRateQuote:
    def people() -> list[uuid.UUID]:
        return [find(FXRateQuote.objects.all(), quote_id, WHAT).recorded_by_id]

    with writing(user, now, people=people) as caller:
        caller.authorize(Action.FINANCE_POOL_MANAGE)
        quote = lock_for_ledger(caller, FXRateQuote, quote_id, WHAT)
        expected.check(quote.version)
        quote.require_waiting()
        decision = caller.authorize(Action.FINANCE_POOL_MANAGE, disallow=[quote.recorded_by_id])
        recorder = caller.colleague(quote.recorded_by_id)
        require_still_trusted(recorder)
        require_independent(user, Action.FINANCE_POOL_MANAGE, recorder, Action.FINANCE_POOL_MANAGE, now=now)
        with caller.elevated():
            hold_pair(quote.base_currency, quote.quote_currency)
            quote.approve(user, now)
        caller.finish(decision, "finance.fxQuote.approve", FX_QUOTE, quote.pk, {"rate_scaled": quote.rate_scaled})
        return quote


def reject_quote(
    user: AppUser, quote_id: uuid.UUID, reason: str, *, expected: VersionGuard, now: datetime
) -> FXRateQuote:
    """Anyone who may record a rate may turn one down, their own included: nothing has been valued with it."""
    with writing(user, now) as caller:
        decision = caller.authorize(Action.FINANCE_POOL_MANAGE)
        quote = lock_for_ledger(caller, FXRateQuote, quote_id, WHAT)
        expected.check(quote.version)
        quote.require_waiting()
        with caller.elevated():
            quote.reject(user, reason.strip(), now)
        caller.finish(decision, "finance.fxQuote.reject", FX_QUOTE, quote.pk, {"rate_scaled": quote.rate_scaled})
        return quote

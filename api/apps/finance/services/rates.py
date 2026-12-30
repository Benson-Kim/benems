"""Which exchange rate is in use. Call everything here with system rights, because work on an event is valued by rates
its people may not see."""

from __future__ import annotations

import uuid
from collections.abc import Collection
from datetime import date, timedelta

from django.db.models import F, OuterRef, Subquery
from django.db.models.functions import Coalesce

from apps.finance.adapters import Gateways
from apps.finance.domain.errors import RateMissingError
from apps.finance.domain.fx import FUNCTIONAL_CURRENCY, FX_RATE_SCALE, MAX_QUOTE_AGE_DAYS
from apps.finance.models import FXRateQuote
from apps.platform.domain.days import day_text
from apps.platform.domain.money import Currency

# Of two rates for one day, the one that came into use last replaced the other.
LATEST = (F("effective_date").desc(), Coalesce("approved_at", "created_at").desc(), F("id").desc())


def latest_quote(base: Currency, quote: Currency) -> FXRateQuote | None:
    pair = FXRateQuote.objects.filter(FXRateQuote.USABLE, base_currency=base.value, quote_currency=quote.value)
    return pair.order_by(*LATEST).first()


def last_reviewed_rate(base: Currency, quote: Currency) -> int | None:
    pair = FXRateQuote.objects.filter(approved_at__isnull=False, base_currency=base.value, quote_currency=quote.value)
    return pair.order_by(*LATEST).values_list("rate_scaled", flat=True).first()


def corrected_rates(quote_ids: Collection[uuid.UUID]) -> dict[uuid.UUID, int]:
    """Those of these rates that another rate for the same day has replaced, each with the rate that did."""
    same_day = FXRateQuote.objects.filter(
        FXRateQuote.USABLE,
        base_currency=OuterRef("base_currency"),
        quote_currency=OuterRef("quote_currency"),
        effective_date=OuterRef("effective_date"),
    ).order_by(*LATEST)
    rows = FXRateQuote.objects.filter(pk__in=quote_ids).annotate(standing=Subquery(same_day.values("rate_scaled")[:1]))
    return dict(rows.exclude(standing=F("rate_scaled")).values_list("pk", "standing"))


class QuotedRates:
    """Values each currency at the newest approved rate of the day, or of the three days before it."""

    def rate(self, currency: Currency, day: date) -> int | None:
        if currency == FUNCTIONAL_CURRENCY:
            return FX_RATE_SCALE
        quotes = FXRateQuote.objects.filter(
            FXRateQuote.USABLE,
            base_currency=currency.value,
            quote_currency=FUNCTIONAL_CURRENCY.value,
            effective_date__range=(day - timedelta(days=MAX_QUOTE_AGE_DAYS), day),
        )
        return quotes.order_by(*LATEST).values_list("rate_scaled", flat=True).first()


def rate_on(currency: Currency, day: date) -> int:
    rate = Gateways.rates.rate(currency, day)
    if rate is None:
        raise RateMissingError(
            f"There is no exchange rate for {currency} on {day_text(day)}, so this cannot be recorded. "
            "Ask a leadership coordinator to record one."
        )
    return rate

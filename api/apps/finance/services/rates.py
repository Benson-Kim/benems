"""Which exchange rate is in use. Call everything here with system rights, because work on an event is valued by rates
its people may not see."""

from __future__ import annotations

from datetime import date, timedelta

from apps.finance.adapters import Gateways
from apps.finance.domain.errors import RateMissingError
from apps.finance.domain.fx import FUNCTIONAL_CURRENCY, FX_RATE_SCALE, MAX_QUOTE_AGE_DAYS
from apps.finance.models import FXRateQuote
from apps.platform.domain.money import Currency

_LATEST = ("-effective_date", "-created_at", "-id")


def latest_quote(base: Currency, quote: Currency) -> FXRateQuote | None:
    pair = FXRateQuote.objects.filter(FXRateQuote.USABLE, base_currency=base.value, quote_currency=quote.value)
    return pair.order_by(*_LATEST).first()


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
        return quotes.order_by(*_LATEST).values_list("rate_scaled", flat=True).first()


def rate_on(currency: Currency, day: date) -> int:
    rate = Gateways.rates.rate(currency, day)
    if rate is None:
        raise RateMissingError(f"There is no exchange rate for {currency} on {day}, so this cannot be recorded.")
    return rate

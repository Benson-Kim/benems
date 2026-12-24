"""Money is a whole number of minor units (cents) with an ISO 4217 currency code, never a fraction."""

from __future__ import annotations

from enum import StrEnum

# The largest whole number a browser client reads without losing precision.
MAX_MINOR = 9_007_199_254_740_991


class Currency(StrEnum):
    KES = "KES"
    USD = "USD"


CURRENCY_CHOICES = [(currency.value, currency.value) for currency in Currency]

"""Exchange rates, wires between currencies and cost-basis lots as treasury staff read them."""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime

from django.db.models import OuterRef, QuerySet, Subquery

from apps.finance.domain.rules import local_day
from apps.finance.models import FundPool, FXConversionTransfer, FXLot, FXRateQuote
from apps.finance.selectors.pages import PageOf
from apps.finance.services.context import (
    FX_LOT,
    FX_QUOTE,
    FX_TRANSFER,
    Caller,
    colleagues,
    find,
    ids_of,
    reading,
)
from apps.finance.services.lots import OLDEST_FIRST
from apps.finance.services.rates import LATEST, corrected_rates
from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.platform.domain.money import Currency
from apps.platform.services.paging import CursorPage, Keyset, cursor_page

QUOTES = Keyset("finance.exchange-rates", ("-effective_date", "-created_at", "-id"))
TRANSFERS = Keyset("finance.exchange-transfers", ("-created_at", "-id"))
LOTS = Keyset("finance.lots", OLDEST_FIRST)


@dataclass(frozen=True, slots=True)
class QuoteView:
    row: FXRateQuote
    people: Mapping[uuid.UUID, str]
    is_current: bool
    is_in_use: bool
    in_use_rate_scaled: int | None
    reviewed_rate_scaled: int | None


@dataclass(frozen=True, slots=True)
class TransferView:
    row: FXConversionTransfer
    people: Mapping[uuid.UUID, str]
    pool_codes: Mapping[uuid.UUID, str]
    rate_effective_date: date
    corrected: Mapping[uuid.UUID, int]
    is_rate_current: bool


def _same_pair() -> QuerySet[FXRateQuote]:
    """The rates of the pair that the row of the outer query is for, the one that counts first."""
    pair = FXRateQuote.objects.filter(
        base_currency=OuterRef("base_currency"), quote_currency=OuterRef("quote_currency")
    )
    return pair.order_by(*LATEST)


def _quotes(caller: Caller, rows: Sequence[FXRateQuote]) -> list[QuoteView]:
    links = ("recorded_by_id", "approved_by_id", "rejected_by_id")
    people = colleagues(caller, [getattr(row, link) for row in rows for link in links])
    today = local_day(caller.now)
    in_use, reviewed = _same_pair().filter(FXRateQuote.USABLE), _same_pair().filter(approved_at__isnull=False)
    compared = {
        pk: found
        for pk, *found in FXRateQuote.objects.filter(pk__in=[row.pk for row in rows]).values_list(
            "pk",
            Subquery(in_use.values("pk")[:1]),
            Subquery(in_use.values("rate_scaled")[:1]),
            Subquery(reviewed.values("rate_scaled")[:1]),
        )
    }
    views = []
    for row in rows:
        in_use_id, in_use_rate, reviewed_rate = compared[row.pk]
        views.append(QuoteView(row, people, row.is_current(today), in_use_id == row.pk, in_use_rate, reviewed_rate))
    return views


def _transfers(caller: Caller, rows: Sequence[FXConversionTransfer]) -> list[TransferView]:
    links = ("initiated_by_id", "approved_by_id", "settled_by_id", "cancelled_by_id")
    people = colleagues(caller, [getattr(row, link) for row in rows for link in links])
    pools = {pool for row in rows for pool in (row.source_pool_id, row.dest_pool_id)}
    codes = dict(FundPool.objects.filter(pk__in=pools).values_list("pk", "code"))
    used = {row.pk: [quote for quote in (row.rate_quote_id, row.functional_quote_id) if quote] for row in rows}
    quotes = FXRateQuote.objects.in_bulk({quote for ids in used.values() for quote in ids})
    corrected = corrected_rates(quotes)
    today = local_day(caller.now)
    return [
        TransferView(
            row,
            people,
            codes,
            quotes[row.rate_quote_id].effective_date,
            corrected,
            all(quotes[pk].is_current(today) for pk in used[row.pk]),
        )
        for row in rows
    ]


def list_quotes(
    user: AppUser,
    *,
    base: Currency | None,
    quote: Currency | None,
    in_use: bool,
    cursor: str | None,
    limit: int,
    now: datetime,
) -> PageOf[QuoteView]:
    with reading(user, now) as caller:
        caller.authorize(Action.FINANCE_POOL_VIEW)
        rows = FXRateQuote.objects.all()
        if base is not None:
            rows = rows.filter(base_currency=base.value)
        if quote is not None:
            rows = rows.filter(quote_currency=quote.value)
        if in_use:
            rows = rows.filter(pk=Subquery(_same_pair().filter(FXRateQuote.USABLE).values("pk")[:1]))
        page = cursor_page(rows, QUOTES, cursor=cursor, limit=limit)
        caller.disclose(FX_QUOTE, ids_of(page.items))
        return PageOf(_quotes(caller, page.items), page.next_cursor)


def get_quote(user: AppUser, quote_id: uuid.UUID, *, now: datetime) -> QuoteView:
    with reading(user, now) as caller:
        caller.authorize(Action.FINANCE_POOL_VIEW)
        row = find(FXRateQuote.objects.all(), quote_id, "Exchange rate")
        caller.disclose(FX_QUOTE, [row.pk])
        return _quotes(caller, [row])[0]


def describe_quote(user: AppUser, row: FXRateQuote, *, now: datetime) -> QuoteView:
    """What a write has just changed and disclosed, for its answer."""
    with reading(user, now) as caller:
        return _quotes(caller, [row])[0]


def list_transfers(user: AppUser, *, cursor: str | None, limit: int, now: datetime) -> PageOf[TransferView]:
    with reading(user, now) as caller:
        caller.authorize(Action.FINANCE_POOL_VIEW)
        page = cursor_page(FXConversionTransfer.objects.all(), TRANSFERS, cursor=cursor, limit=limit)
        caller.disclose(FX_TRANSFER, ids_of(page.items))
        return PageOf(_transfers(caller, page.items), page.next_cursor)


def get_transfer(user: AppUser, transfer_id: uuid.UUID, *, now: datetime) -> TransferView:
    with reading(user, now) as caller:
        caller.authorize(Action.FINANCE_POOL_VIEW)
        row = find(FXConversionTransfer.objects.all(), transfer_id, "Transfer")
        caller.disclose(FX_TRANSFER, [row.pk])
        return _transfers(caller, [row])[0]


def describe_transfer(user: AppUser, row: FXConversionTransfer, *, now: datetime) -> TransferView:
    """What a write has just changed and disclosed, for its answer."""
    with reading(user, now) as caller:
        return _transfers(caller, [row])[0]


def list_lots(
    user: AppUser, pool_id: uuid.UUID, *, spent: bool, cursor: str | None, limit: int, now: datetime
) -> CursorPage[FXLot]:
    with reading(user, now) as caller:
        caller.authorize(Action.FINANCE_POOL_VIEW)
        find(FundPool.objects.all(), pool_id, "Fund pool")
        rows = FXLot.objects.filter(fund_pool_id=pool_id)
        if not spent:
            rows = rows.filter(remaining_lot_minor__gt=0)
        page = cursor_page(rows, LOTS, cursor=cursor, limit=limit)
        caller.disclose(FX_LOT, ids_of(page.items))
        return page

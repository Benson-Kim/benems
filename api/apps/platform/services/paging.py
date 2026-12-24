"""Paging applied in the database, so a list never loads more rows than one page.

Offset paging (Page) suits short lists a person jumps around in. Cursor paging (Keyset and cursor_page)
suits long or busy lists: it reads the same rows however deep the page, and a row added or removed
meanwhile never shifts the next page.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any, TypeVar

from django.core import signing
from django.db.models import Field, Model, Q, QuerySet

from apps.platform.domain.errors import ValidationError

MAX_PAGE_SIZE = 100
MAX_OFFSET = 1_000_000
MAX_CURSOR_LENGTH = 1024
INVALID_CURSOR = "The cursor is not valid. Start again from the first page."
_M = TypeVar("_M", bound=Model)


@dataclass(frozen=True, slots=True)
class OffsetPage[M]:
    items: list[M]
    next_offset: int | None


@dataclass(frozen=True, slots=True)
class Page:
    offset: int = 0
    limit: int = 50

    def __post_init__(self) -> None:
        if not 0 <= self.offset <= MAX_OFFSET or not 1 <= self.limit <= MAX_PAGE_SIZE:
            raise ValidationError(f"offset must be between 0 and {MAX_OFFSET} and limit between 1 and {MAX_PAGE_SIZE}.")

    def of(self, queryset: QuerySet[_M]) -> OffsetPage[_M]:
        """Reads one row beyond the page, which is how the last page is recognised without a count."""
        rows = list(queryset[self.offset : self.offset + self.limit + 1])
        end = self.offset + self.limit
        return OffsetPage(rows[: self.limit], end if len(rows) > self.limit and end <= MAX_OFFSET else None)


@dataclass(frozen=True, slots=True)
class Keyset:
    """A list's sort order for cursor paging, such as ``("-created_at", "id")``.

    ``name`` binds a cursor to its list, so a cursor from one list is refused by another. Every field must
    be a non-null column of the model and the last one unique, so the order is total and no row is skipped
    or repeated.
    """

    name: str
    ordering: tuple[str, ...]

    def fields(self) -> list[tuple[str, bool]]:
        return [(item.removeprefix("-"), item.startswith("-")) for item in self.ordering]


@dataclass(frozen=True, slots=True)
class CursorPage[M]:
    items: list[M]
    next_cursor: str | None


def _column(model: type[Model], keyset: Keyset, name: str) -> Field[Any, Any]:
    field = model._meta.get_field(name)
    if not isinstance(field, Field) or not field.concrete or field.null:
        raise ValueError(f"Keyset {keyset.name!r}: {name} must be a non-null column.")
    if field.is_relation and name != field.attname:
        # Ordering by a relation sorts by the related model, while the filter compares keys.
        raise ValueError(f"Keyset {keyset.name!r}: use the column {field.attname}, not the relation {name}.")
    return field


def _check(model: type[Model], keyset: Keyset) -> None:
    if not keyset.ordering:
        raise ValueError(f"Keyset {keyset.name!r} has no ordering.")
    for position, (name, _) in enumerate(keyset.fields()):
        field = _column(model, keyset, name)
        last = position == len(keyset.ordering) - 1
        if last and not (field.primary_key or field.unique):
            raise ValueError(f"Keyset {keyset.name!r}: the last field, {name}, must be unique.")


def _plain(value: Any) -> Any:
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, uuid.UUID | Decimal):
        return str(value)
    return value


def _salt(keyset: Keyset) -> str:
    return f"paging.cursor.{keyset.name}"


def _encode(model: type[Model], keyset: Keyset, row: Model) -> str:
    values = [_plain(getattr(row, _column(model, keyset, name).attname)) for name, _ in keyset.fields()]
    cursor = signing.dumps(values, salt=_salt(keyset), compress=True)
    if len(cursor) > MAX_CURSOR_LENGTH:
        raise ValueError(f"Keyset {keyset.name!r} makes cursors too long; sort by shorter fields.")
    return cursor


def _decode(model: type[Model], keyset: Keyset, cursor: str) -> list[Any]:
    if len(cursor) > MAX_CURSOR_LENGTH:
        raise ValidationError(INVALID_CURSOR)
    try:
        raw = signing.loads(cursor, salt=_salt(keyset))
    except signing.BadSignature:
        raise ValidationError(INVALID_CURSOR) from None
    fields = keyset.fields()
    if not isinstance(raw, list) or len(raw) != len(fields):
        raise ValidationError(INVALID_CURSOR)
    try:
        return [_column(model, keyset, name).to_python(value) for (name, _), value in zip(fields, raw, strict=True)]
    except Exception:
        raise ValidationError(INVALID_CURSOR) from None


def _after(keyset: Keyset, values: list[Any]) -> Q:
    """Rows strictly after ``values`` in the keyset's order: the first differing field decides."""
    condition = Q(pk__in=[])
    fields = keyset.fields()
    for position, (name, descending) in enumerate(fields):
        step = Q(**{f"{name}__{'lt' if descending else 'gt'}": values[position]})
        for earlier in range(position):
            step &= Q(**{fields[earlier][0]: values[earlier]})
        condition |= step
    # Implied by the rest, but only a plain bound on the leading column lets the database seek in the index.
    name, descending = fields[0]
    return Q(**{f"{name}__{'lte' if descending else 'gte'}": values[0]}) & condition


def cursor_page[M: Model](queryset: QuerySet[M], keyset: Keyset, *, cursor: str | None, limit: int) -> CursorPage[M]:
    """One page of ``queryset`` in the keyset's order, starting after ``cursor`` (None: the first page)."""
    if not 1 <= limit <= MAX_PAGE_SIZE:
        raise ValidationError(f"limit must be between 1 and {MAX_PAGE_SIZE}.")
    model = queryset.model
    _check(model, keyset)
    ordered = queryset.order_by(*keyset.ordering)
    if cursor:
        ordered = ordered.filter(_after(keyset, _decode(model, keyset, cursor)))
    rows = list(ordered[: limit + 1])
    items = rows[:limit]
    next_cursor = _encode(model, keyset, items[-1]) if len(rows) > limit else None
    return CursorPage(items=items, next_cursor=next_cursor)

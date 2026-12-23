"""Offset paging applied in the database, so a list never loads more rows than one page."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TypeVar

from django.db.models import Model, QuerySet

from apps.platform.domain.errors import ValidationError

MAX_PAGE_SIZE = 100
MAX_OFFSET = 1_000_000
_M = TypeVar("_M", bound=Model)


@dataclass(frozen=True, slots=True)
class Page:
    offset: int = 0
    limit: int = 50

    def __post_init__(self) -> None:
        if not 0 <= self.offset <= MAX_OFFSET or not 1 <= self.limit <= MAX_PAGE_SIZE:
            raise ValidationError(f"offset must be between 0 and {MAX_OFFSET} and limit between 1 and {MAX_PAGE_SIZE}.")

    def apply(self, queryset: QuerySet[_M]) -> QuerySet[_M]:
        return queryset[self.offset : self.offset + self.limit]

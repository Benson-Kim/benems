"""Conditions the models' check constraints share."""

from __future__ import annotations

from collections.abc import Iterable
from enum import StrEnum

from django.db.models import Q, Value
from django.db.models.functions import Trim
from django.db.models.lookups import Exact


def filled(name: str) -> Q:
    """The text holds more than spaces."""
    return ~Q(Exact(Trim(name), Value("")))


def one_of(name: str, values: Iterable[StrEnum]) -> Q:
    return Q(**{f"{name}__in": sorted(value.value for value in values)})


def choices(enum: type[StrEnum]) -> list[tuple[str, str]]:
    return [(member.value, member.value.replace("_", " ").capitalize()) for member in enum if member.value]

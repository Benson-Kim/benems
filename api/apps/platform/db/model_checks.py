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


# How everything sealed begins: the format's version byte, then the zeros that lead the time of sealing.
_SEALED_START = "gAAAA"


def sealed(*names: str) -> Q:
    """No readable text is stored in these columns, whoever writes them."""
    condition = Q()
    for name in names:
        condition &= Q(**{name: ""}) | Q(**{f"{name}__startswith": _SEALED_START})
    return condition


def one_of(name: str, values: Iterable[StrEnum]) -> Q:
    return Q(**{f"{name}__in": sorted(value.value for value in values)})


def choices(enum: type[StrEnum]) -> list[tuple[str, str]]:
    return [(member.value, member.value.replace("_", " ").capitalize()) for member in enum if member.value]

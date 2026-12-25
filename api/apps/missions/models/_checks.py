"""Conditions and columns the models share."""

from __future__ import annotations

from collections.abc import Iterable
from enum import StrEnum
from typing import Any

from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Trim

from apps.missions.domain.rules import MAX_COUNT


def choices(enum: type[StrEnum]) -> list[tuple[str, str]]:
    return [(member.value, member.value.replace("_", " ").capitalize()) for member in enum]


def one_of(name: str, values: Iterable[StrEnum]) -> Q:
    return Q(**{f"{name}__in": sorted(value.value for value in values)})


def trimmed(name: str) -> Q:
    return ~Q(**{name: ""}) & Q(**{name: Trim(name)})


def in_order(first: str, last: str) -> Q:
    return Q(**{f"{last}__isnull": True}) | Q(**{f"{first}__isnull": False, f"{last}__gte": F(first)})


def at_most(name: str, limit: int = MAX_COUNT) -> Q:
    return Q(**{f"{name}__isnull": True}) | Q(**{f"{name}__lte": limit})


def choice(enum: type[StrEnum], default: StrEnum | None = None, **extra: Any) -> models.CharField[str, str]:
    if default is not None:
        extra["default"] = default.value
    return models.CharField(max_length=32, choices=choices(enum), **extra)


def count(**extra: Any) -> models.PositiveIntegerField[int | None, int | None]:
    return models.PositiveIntegerField(null=True, blank=True, **extra)

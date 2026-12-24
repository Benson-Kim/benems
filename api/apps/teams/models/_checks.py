"""Conditions and columns the models share."""

from __future__ import annotations

from collections.abc import Iterable
from enum import StrEnum

from django.db.models import F, Q
from django.db.models.functions import Trim


def one_of(name: str, values: Iterable[StrEnum]) -> Q:
    return Q(**{f"{name}__in": sorted(value.value for value in values)})


def trimmed(name: str) -> Q:
    return ~Q(**{name: ""}) & Q(**{name: Trim(name)})


def choices(enum: type[StrEnum]) -> list[tuple[str, str]]:
    return [(member.value, member.value.replace("_", " ").capitalize()) for member in enum]


def in_order(first: str, last: str) -> Q:
    return Q(**{f"{first}__isnull": True}) | Q(**{f"{last}__isnull": True}) | Q(**{f"{last}__gte": F(first)})


# An archived record says why, and a current one has no reason left over.
ARCHIVE_EXPLAINED = (Q(archived_at__isnull=True) & Q(archive_reason="")) | (
    Q(archived_at__isnull=False) & ~Q(archive_reason="")
)


def scope_kind_matches(prefix: str, kind: str) -> Q:
    """The kind column is set exactly when the id is, so the composite key to the registry applies."""
    return Q(**{f"{prefix}_id__isnull": True, f"{prefix}_kind__isnull": True}) | Q(
        **{f"{prefix}_id__isnull": False, f"{prefix}_kind__isnull": False, f"{prefix}_kind": kind}
    )

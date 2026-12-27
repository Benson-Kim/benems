"""Column types the chat tables need."""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from django.db import models
from django.db.backends.base.base import BaseDatabaseWrapper
from django.db.models import Q
from django.db.models.functions import Length
from django.db.models.lookups import Exact, IntegerGreaterThanOrEqual, IntegerLessThanOrEqual

if TYPE_CHECKING:
    _Field = models.Field[Any, Any]
else:
    _Field = models.Field


class UuidListField(_Field):
    """A list of ids, as one array where the database has arrays."""

    description = "List of ids"

    def db_type(self, connection: BaseDatabaseWrapper) -> str:
        return "uuid[]" if connection.vendor == "postgresql" else "text"

    def from_db_value(self, value: Any, expression: object, connection: object) -> list[uuid.UUID]:
        found = json.loads(value) if isinstance(value, str) else value
        return [item if isinstance(item, uuid.UUID) else uuid.UUID(str(item)) for item in found or ()]

    def to_python(self, value: object) -> list[uuid.UUID]:
        return self.from_db_value(value, None, None)

    def get_db_prep_value(self, value: Any, connection: BaseDatabaseWrapper, prepared: bool = False) -> Any:
        ids: Iterable[uuid.UUID] = value or ()
        return list(ids) if connection.vendor == "postgresql" else json.dumps([str(item) for item in ids])


def has_bytes(name: str, count: int) -> Q:
    return Q(Exact(Length(name), count))


def between_bytes(name: str, least: int, most: int) -> Q:
    return Q(IntegerGreaterThanOrEqual(Length(name), least)) & Q(IntegerLessThanOrEqual(Length(name), most))


def empty_or(name: str, condition: Q) -> Q:
    return Q(**{f"{name}__isnull": True}) | condition

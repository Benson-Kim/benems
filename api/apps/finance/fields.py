"""A list of account ids: a native uuid array on the production database, JSON text elsewhere."""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from django.db import models
from django.db.backends.base.base import BaseDatabaseWrapper

# The field base takes type arguments only while type checking.
if TYPE_CHECKING:
    _Field = models.Field[Any, Any]
else:
    _Field = models.Field


class UuidListField(_Field):
    def db_type(self, connection: BaseDatabaseWrapper) -> str:
        return "uuid[]" if connection.vendor == "postgresql" else "text"

    def get_prep_value(self, value: Iterable[uuid.UUID | str] | None) -> list[uuid.UUID] | None:
        if value is None:
            return None
        return [item if isinstance(item, uuid.UUID) else uuid.UUID(str(item)) for item in value]

    def get_db_prep_value(
        self, value: Iterable[uuid.UUID | str] | None, connection: BaseDatabaseWrapper, prepared: bool = False
    ) -> Any:
        items = self.get_prep_value(value)
        if items is None or connection.vendor == "postgresql":
            return items
        return json.dumps([str(item) for item in items])

    def from_db_value(self, value: Any, expression: Any, connection: BaseDatabaseWrapper) -> list[uuid.UUID] | None:
        return self.to_python(value)

    def to_python(self, value: Any) -> list[uuid.UUID] | None:
        if value is None:
            return None
        items = json.loads(value) if isinstance(value, str) else value
        return [item if isinstance(item, uuid.UUID) else uuid.UUID(str(item)) for item in items]

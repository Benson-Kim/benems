"""The body of a PATCH: a field left out keeps its value, and only a nullable one may be cleared with null."""

from __future__ import annotations

from typing import Any, ClassVar, Self

from pydantic import model_validator

from apps.identity.api.schemas import Strict


class Changes(Strict):
    CLEARABLE: ClassVar[frozenset[str]] = frozenset()

    @model_validator(mode="after")
    def _names_a_change(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("Send at least one field to change.")
        refused = sorted(name for name in self.model_fields_set - self.CLEARABLE if getattr(self, name) is None)
        if refused:
            raise ValueError(f"These fields cannot be null: {', '.join(refused)}.")
        return self

    def changes(self) -> dict[str, Any]:
        return {name: getattr(self, name) for name in type(self).model_fields if name in self.model_fields_set}

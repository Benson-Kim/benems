"""Which columns hold personal data, for exports and for retention.

Each app that keeps rows about a beneficiary registers its own columns from AppConfig.ready().
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from enum import StrEnum

from django.db.models import Model


class Sensitivity(StrEnum):
    """PERSONAL identifies or describes someone; SENSITIVE is free text, contact, identity or money."""

    PERSONAL = "personal"
    SENSITIVE = "sensitive"


@dataclass(frozen=True, slots=True)
class PersonalColumn:
    model: type[Model]
    column: str
    sensitivity: Sensitivity
    # False when the table refuses every change and the value is not sealed under the person's own key.
    erasable: bool


_columns: dict[type[Model], tuple[PersonalColumn, ...]] = {}


def register_personal_columns(
    model: type[Model], columns: Mapping[str, Sensitivity], *, append_only: bool = False, sealed: Collection[str] = ()
) -> None:
    for column in columns:
        model._meta.get_field(column)
    _columns[model] = tuple(
        PersonalColumn(model, column, sensitivity, erasable=not append_only or column in sealed)
        for column, sensitivity in columns.items()
    )


def personal_columns() -> list[PersonalColumn]:
    """Every registered column, by table and then in the order it was registered."""
    return [column for model in sorted(_columns, key=lambda model: model._meta.db_table) for column in _columns[model]]

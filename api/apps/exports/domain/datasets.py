"""What can be exported. The app that owns the data registers a dataset; this app decides who gets which rows."""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Protocol

from apps.identity.domain.policy import Action
from apps.identity.domain.roles import ScopeType, SensitivityTier

Cell = str | int | float | Decimal | date | None


class Sensitivity(StrEnum):
    NONE = "none"
    PERSONAL = "personal"
    SENSITIVE = "sensitive"
    SAFEGUARDING = "safeguarding"


_ORDER = tuple(Sensitivity)
CLEARANCE: Mapping[Sensitivity, SensitivityTier] = {
    Sensitivity.NONE: SensitivityTier.STANDARD,
    Sensitivity.PERSONAL: SensitivityTier.STANDARD,
    Sensitivity.SENSITIVE: SensitivityTier.RESTRICTED,
    Sensitivity.SAFEGUARDING: SensitivityTier.SAFEGUARDING,
}
# Fields at these levels leave the system only with a second person's approval, however few rows there are.
ALWAYS_APPROVED = frozenset({Sensitivity.SENSITIVE, Sensitivity.SAFEGUARDING})


def highest(levels: Iterable[Sensitivity]) -> Sensitivity:
    return max(levels, key=_ORDER.index, default=Sensitivity.NONE)


@dataclass(frozen=True, slots=True)
class Column:
    key: str
    label: str
    sensitivity: Sensitivity


@dataclass(frozen=True, slots=True, order=True)
class RowScope:
    """The event, school or retreat a row belongs to; organization-wide rows have no id."""

    scope_type: ScopeType
    scope_id: uuid.UUID | None = None


@dataclass(frozen=True, slots=True)
class Row:
    scope: RowScope
    # One value per dataset column, in the same order.
    values: tuple[Cell, ...]
    # Everyone the row is about, by a stable id. A row about nobody, such as a total, leaves it empty.
    subjects: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class Reach:
    """Where the reader may look, so a dataset can filter in its query. Every returned row is checked again."""

    everything: bool
    scopes: frozenset[RowScope] = frozenset()
    # Events whose retreat days and sessions are included.
    events_with_retreats: frozenset[uuid.UUID] = frozenset()
    # Who will read the file, for a dataset that shows some people less in a row than others.
    reader_id: uuid.UUID | None = field(default=None, compare=False)


class Dataset(Protocol):
    @property
    def key(self) -> str: ...

    @property
    def label(self) -> str: ...

    @property
    def row_scope(self) -> str:
        """Which records are included, in words for the person asking."""
        ...

    @property
    def columns(self) -> tuple[Column, ...]: ...

    @property
    def withheld(self) -> tuple[str, ...]:
        """Fields that are never exported, in words."""
        ...

    @property
    def read_action(self) -> Action:
        """What the reader must be allowed to do with these records; permission to export is not enough."""
        ...

    @property
    def row_sensitivity(self) -> Sensitivity:
        """The level of a record simply appearing here, whichever columns are chosen."""
        ...

    def rows(self, reach: Reach) -> Iterable[Row]: ...


# A key is part of the address, of the file name and of the audit record.
KEY_PATTERN = r"^[a-z0-9][a-z0-9_-]{0,63}$"
_datasets: dict[str, Dataset] = {}


def register_dataset(dataset: Dataset) -> None:
    if not re.fullmatch(KEY_PATTERN, dataset.key) or dataset.key.endswith("\n"):
        raise ValueError(f"Not a dataset key: {dataset.key!r}")
    keys = {column.key for column in dataset.columns}
    labels = {column.label for column in dataset.columns}
    if not keys or not len(keys) == len(labels) == len(dataset.columns):
        raise ValueError(f"Dataset {dataset.key!r} needs columns with different keys and labels.")
    _datasets[dataset.key] = dataset


def unregister_dataset(key: str) -> None:
    _datasets.pop(key, None)


def dataset(key: str) -> Dataset | None:
    return _datasets.get(key)


def all_datasets() -> list[Dataset]:
    return sorted(_datasets.values(), key=lambda item: item.label)

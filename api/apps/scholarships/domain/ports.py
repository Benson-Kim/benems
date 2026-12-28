"""What this module needs from outside it."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class GraduateSnapshot:
    graduate_id: uuid.UUID
    display_name: str
    is_active: bool = True
    # Another record was kept for this person, and new cases go there.
    is_merged: bool = False


@dataclass(frozen=True, slots=True)
class PersonRecords:
    """Every record of one person, duplicates merged together included, and the accounts linked to them now."""

    record_ids: frozenset[uuid.UUID]
    account_ids: frozenset[uuid.UUID]


@dataclass(frozen=True, slots=True)
class EnrollmentSnapshot:
    enrollment_id: uuid.UUID
    graduate_id: uuid.UUID
    label: str


class GraduateDirectoryPort(Protocol):
    """Who the graduates are. Implementations answer about anyone; the caller has authorized the question."""

    def hold(self, graduate_id: uuid.UUID) -> GraduateSnapshot | None:
        """Keep the record as it is until the transaction ends, so it is neither merged nor erased meanwhile."""

    def get(self, graduate_id: uuid.UUID) -> GraduateSnapshot | None: ...

    def get_many(self, graduate_ids: Iterable[uuid.UUID]) -> Mapping[uuid.UUID, GraduateSnapshot]: ...

    def search(self, text: str, limit: int) -> frozenset[uuid.UUID]: ...

    def person(self, graduate_id: uuid.UUID) -> PersonRecords: ...

    def count_people(self, graduate_ids: Iterable[uuid.UUID]) -> int:
        """Each person once, however many of the records were merged into one."""

    def records_of(self, account_id: uuid.UUID) -> frozenset[uuid.UUID]:
        """The records that are this account's own, duplicates merged into them included."""

    def get_enrollment(self, enrollment_id: uuid.UUID) -> EnrollmentSnapshot | None: ...


class PolicyGatePort(Protocol):
    def decisions_enabled(self) -> bool: ...

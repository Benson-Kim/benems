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


@dataclass(frozen=True, slots=True)
class EnrollmentSnapshot:
    enrollment_id: uuid.UUID
    graduate_id: uuid.UUID
    label: str


class GraduateDirectoryPort(Protocol):
    """Who the graduates are. Implementations answer about anyone; the caller has authorized the question."""

    def get(self, graduate_id: uuid.UUID) -> GraduateSnapshot | None: ...

    def get_many(self, graduate_ids: Iterable[uuid.UUID]) -> Mapping[uuid.UUID, GraduateSnapshot]: ...

    def search(self, text: str, limit: int) -> frozenset[uuid.UUID]: ...

    def get_enrollment(self, enrollment_id: uuid.UUID) -> EnrollmentSnapshot | None: ...


class PolicyGatePort(Protocol):
    def decisions_enabled(self) -> bool: ...

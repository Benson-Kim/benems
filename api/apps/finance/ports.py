"""What this module needs from the rest of the system."""

from __future__ import annotations

import uuid
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Protocol

from apps.platform.domain.money import Currency


@dataclass(frozen=True, slots=True)
class EventSnapshot:
    event_id: uuid.UUID
    name: str
    # Whether its finances may still change.
    is_open: bool = True


class EventGateway(Protocol):
    """Which events exist. The caller has authorized the question."""

    def hold(self, event_id: uuid.UUID) -> EventSnapshot | None:
        """Keep the event as it is until the transaction ends."""

    def get_many(self, event_ids: Iterable[uuid.UUID]) -> Mapping[uuid.UUID, EventSnapshot]: ...


@dataclass(frozen=True, slots=True)
class StudentSnapshot:
    beneficiary_id: uuid.UUID
    name: str
    code: str
    # Of the record that was kept, when this one was merged: whoever has gone on to college is a child no longer.
    school_id: uuid.UUID
    is_child: bool
    merged_into_id: uuid.UUID | None = None


@dataclass(frozen=True, slots=True)
class StudentChoice:
    beneficiary_id: uuid.UUID
    name: str
    code: str
    school: str
    # Whether they are at school or at college, in the words the records use.
    stage: str


class StudentDirectory(Protocol):
    """The people an allocation may name. The caller has authorized the question."""

    def hold(self, beneficiary_id: uuid.UUID) -> bool:
        """Keep the record from being merged or erased until the transaction ends. False when there is none."""

    def require_eligible(self, beneficiary_id: uuid.UUID) -> None:
        """Refuse anyone but a current college student or schoolchild. Call it while holding the record."""

    def search(self, text: str, *, by_name: bool, limit: int, not_of: uuid.UUID) -> Sequence[StudentChoice]:
        """Those who may be named and whose code is ``text``, or with ``by_name`` whose name holds it, without the
        account ``not_of``."""

    def records_of(self, beneficiary_id: uuid.UUID) -> Collection[uuid.UUID]:
        """This record and every duplicate that was merged with it."""

    def get_many(self, beneficiary_ids: Iterable[uuid.UUID]) -> Mapping[uuid.UUID, StudentSnapshot]: ...


class ReceiptStore(Protocol):
    def attach(self, document_id: uuid.UUID, record_id: uuid.UUID, event_id: uuid.UUID) -> None:
        """Bind a checked receipt of this event to one record for good, or refuse."""


class RateSource(Protocol):
    def rate(self, currency: Currency, day: date) -> int | None:
        """What one minor unit is worth in the functional currency on this day, times ``FX_RATE_SCALE``. None when
        nobody has set a rate, which refuses the posting."""

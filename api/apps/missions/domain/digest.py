"""A fingerprint of the plan that people approve.

It covers what an approver decides on: dates, venues, planned numbers, sessions and what must be arranged. What
happens while the plan is carried out, such as attendance, actual numbers, a booking being confirmed or a task being
finished, leaves it unchanged, so recording it never costs an approval."""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import asdict, dataclass
from datetime import date, time


@dataclass(frozen=True, slots=True)
class PlannedCount:
    school_id: uuid.UUID
    planned: int | None


@dataclass(frozen=True, slots=True)
class PlannedSession:
    session_id: uuid.UUID
    title: str
    start: time | None
    end: time | None
    is_cancelled: bool


@dataclass(frozen=True, slots=True)
class PlannedDay:
    number: int
    local_date: date | None
    venue: str
    is_cancelled: bool
    sessions: tuple[PlannedSession, ...]
    counts: tuple[PlannedCount, ...]


@dataclass(frozen=True, slots=True)
class PlannedActivity:
    event_id: uuid.UUID
    type: str
    starts_on: date | None
    ends_on: date | None
    venue: str
    is_cancelled: bool
    school_id: uuid.UUID | None = None
    planned_count: int | None = None


@dataclass(frozen=True, slots=True)
class PlannedItem:
    item_id: uuid.UUID
    category: str
    label: str
    required: int | None
    unit: str
    is_cancelled: bool


@dataclass(frozen=True, slots=True)
class Programme:
    starts_on: date | None
    ends_on: date | None
    venue: str
    activities: tuple[PlannedActivity, ...] = ()
    days: tuple[PlannedDay, ...] = ()
    logistics: tuple[PlannedItem, ...] = ()


def programme_digest(programme: Programme) -> str:
    """The same for the same plan, whatever order its parts are read in."""
    plan = asdict(programme)
    plan["activities"] = sorted(plan["activities"], key=lambda one: str(one["event_id"]))
    plan["logistics"] = sorted(plan["logistics"], key=lambda one: str(one["item_id"]))
    plan["days"] = sorted(plan["days"], key=lambda one: one["number"])
    for day in plan["days"]:
        day["sessions"] = sorted(day["sessions"], key=lambda one: str(one["session_id"]))
        day["counts"] = sorted(day["counts"], key=lambda one: str(one["school_id"]))
    canonical = json.dumps(plan, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

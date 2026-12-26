"""What must be arranged for an event. Its cost belongs to the budget, not here."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.missions.domain import rules
from apps.missions.domain.enums import LogisticsCategory, LogisticsState
from apps.missions.domain.errors import ProgrammeClosedError
from apps.missions.models import LogisticsItem
from apps.missions.selectors.visibility import find_event
from apps.missions.services.context import (
    LOGISTICS,
    acting,
    before_locking_records,
    event_target,
    finish,
    hold_caller,
    hold_members,
    named,
)
from apps.missions.services.plan import changing_plan, hold_programme
from apps.platform.domain.errors import ConflictError, NotFoundError
from apps.platform.domain.text import normalize_label
from apps.platform.records import VersionGuard


@dataclass(frozen=True, slots=True)
class NewItem:
    category: LogisticsCategory
    label: str
    required_quantity: int | None = None
    unit: str = ""
    responsible_id: uuid.UUID | None = None


def add_item(user: AppUser, event_id: uuid.UUID, new: NewItem, *, now: datetime) -> LogisticsItem:
    with acting(user, now) as caller:
        seen = find_event(caller, event_id)
        decision = caller.authorize(Action.EVENT_EDIT, event_target(seen))
        people = named(new.responsible_id)
        hold_caller(caller, joining=people)
        held = hold_programme(caller, seen)
        held.require_open()
        hold_members(caller, people)
        with changing_plan(caller, held.root):
            if LogisticsItem.objects.filter(event=held.event).count() >= rules.MAX_LOGISTICS:
                raise ConflictError(f"An event has at most {rules.MAX_LOGISTICS} logistics items.")
            item = LogisticsItem.objects.create(
                event=held.event,
                category=new.category.value,
                label=normalize_label(new.label),
                required_quantity=new.required_quantity,
                unit=normalize_label(new.unit),
                responsible_id=new.responsible_id,
                created_at=now,
                updated_at=now,
            )
        finish(caller, decision, "event.logistics.add", LOGISTICS, item.pk, {"event_id": str(event_id)})
        return item


def update_item(
    user: AppUser,
    event_id: uuid.UUID,
    item_id: uuid.UUID,
    changes: Mapping[str, Any],
    expected: VersionGuard,
    *,
    now: datetime,
) -> LogisticsItem:
    """Arranging something leaves the approved plan alone; asking for more or for something else does not."""
    with acting(user, now) as caller:
        seen = find_event(caller, event_id)
        decision = caller.authorize(Action.EVENT_EDIT, event_target(seen))
        people = named(changes.get("responsible_id"))
        hold_caller(caller, joining=people)
        held = hold_programme(caller, seen)
        held.require_open()
        hold_members(caller, people)
        with changing_plan(caller, held.root):
            before_locking_records("logistics")
            item = LogisticsItem.objects.select_for_update().filter(event=held.event, pk=item_id).first()
            if item is None:
                raise NotFoundError("Logistics item not found.")
            expected.check(item.version)
            values = {
                name: normalize_label(value) if name in {"label", "unit"} else value for name, value in changes.items()
            }
            if "state" in values:
                rules.move_logistics(LogisticsState(item.state), LogisticsState(values["state"]))
            elif item.state == LogisticsState.CANCELLED:
                raise ProgrammeClosedError("Bring the item back before changing it.")
            changed = item.apply(values)
            if changed:
                item.save_revision(changed, now)
        finish(
            caller,
            decision,
            "event.logistics.update",
            LOGISTICS,
            item.pk,
            {
                "event_id": str(event_id),
                "fields": sorted("responsible" if name == "responsible_id" else name for name in changed),
            },
        )
        return item

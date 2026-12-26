"""Events as finance sees them, with whether their money may still change."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping

from django.db import connection

from apps.finance.ports import EventGateway, EventSnapshot
from apps.missions.domain.enums import EventPhase
from apps.missions.domain.rules import may_change_finances
from apps.missions.models import ProgrammeEvent
from apps.missions.services.context import ProgrammeStep, before_locking
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction


def _share(step: ProgrammeStep, event_id: uuid.UUID) -> None:
    """Payments on one event do not wait for each other, but a change of the programme waits for them."""
    before_locking(step, event_id)
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 FROM missions_programmeevent WHERE id = %s FOR SHARE", [event_id])


def _snapshot(event: ProgrammeEvent) -> EventSnapshot:
    root = event.parent_event or event
    is_kept = event.archived_at is None and root.archived_at is None
    is_open = is_kept and may_change_finances(EventPhase(root.phase), EventPhase(event.phase))
    return EventSnapshot(event.pk, event.title, is_open=is_open)


class ProgrammeEventGateway:
    """An event can be registered for access without being planned here. ``registered`` answers for those."""

    def __init__(self, registered: EventGateway) -> None:
        self._registered = registered

    def hold(self, event_id: uuid.UUID) -> EventSnapshot | None:
        with rls_transaction(SYSTEM_CONTEXT):
            seen = ProgrammeEvent.objects.filter(pk=event_id).first()
            if seen is None:
                return self._registered.hold(event_id)
            _share(ProgrammeStep.ROOT, seen.parent_event_id or seen.pk)
            if seen.parent_event_id is not None:
                _share(ProgrammeStep.EVENT, seen.pk)
            return self.get_many([event_id]).get(event_id)

    def get_many(self, event_ids: Iterable[uuid.UUID]) -> Mapping[uuid.UUID, EventSnapshot]:
        wanted = set(event_ids)
        with rls_transaction(SYSTEM_CONTEXT):
            events = ProgrammeEvent.objects.filter(pk__in=wanted).select_related("parent_event")
            found = {event.pk: _snapshot(event) for event in events}
        return {**self._registered.get_many(wanted - found.keys()), **found}

"""Request bodies turned into what the services take."""

from __future__ import annotations

from apps.missions.api import schemas as s
from apps.missions.domain.programme import EventType
from apps.missions.services import events


def event_draft(body: s.EventCreate | s.MissionCreate, type: EventType) -> events.EventDraft:
    return events.EventDraft(
        type=type,
        title=body.title,
        edition=body.edition,
        owner_id=body.owner_id,
        local_date=body.local_date,
        local_time=body.local_time,
        timezone=body.timezone,
        venue=body.venue,
    )

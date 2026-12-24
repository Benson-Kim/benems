from __future__ import annotations

from apps.identity.api.endpoints import route
from apps.identity.api.routing import Route
from apps.missions.api.views import events, missions, retreats

ROUTES: tuple[Route, ...] = (
    route("events", "events", GET=events.list_events, POST=events.create_event),
    route("events/{event_id}", "event", GET=events.get_event, PATCH=events.update_event),
    route("events/{event_id}/archive", "event-archive", POST=events.archive_event),
    route("events/{event_id}/restore", "event-restore", POST=events.restore_event),
    route("events/{event_id}/retreat-days", "event-retreat-days", GET=retreats.list_days, POST=retreats.create_day),
    route("missions", "missions", GET=missions.list_missions, POST=missions.create_mission),
    route("missions/{event_id}", "mission", GET=missions.get_mission, PATCH=missions.update_mission),
    route("retreat-days/{day_id}", "retreat-day", GET=retreats.get_day, PATCH=retreats.update_day),
    route(
        "retreat-days/{day_id}/sessions",
        "retreat-day-sessions",
        GET=retreats.list_sessions,
        POST=retreats.create_session,
    ),
    route("retreat-sessions/{session_id}", "retreat-session", GET=retreats.get_session, PATCH=retreats.update_session),
    route(
        "retreat-sessions/{session_id}/facilitators",
        "retreat-session-facilitators",
        GET=retreats.list_facilitators,
        POST=retreats.assign_facilitator,
    ),
    route(
        "facilitator-assignments/{assignment_id}/release",
        "facilitator-assignment-release",
        POST=retreats.release_facilitator,
    ),
)

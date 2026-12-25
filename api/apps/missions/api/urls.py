from __future__ import annotations

from apps.identity.api.endpoints import route
from apps.identity.api.routing import Route
from apps.missions.api import views_events as events
from apps.missions.api import views_missions as missions
from apps.missions.api import views_retreats as retreats

_EVENT = "events/{event_id}"
_TRIP = "mission-trips/{mission_id}"
_DAY = "retreat-days/{day_id}"

ROUTES: tuple[Route, ...] = (
    route("events", "events", GET=events.list_events, POST=events.create_event),
    route("events/schools", "event-schools", GET=events.list_schools),
    route(_EVENT, "event", GET=events.get_event, PATCH=events.update_event),
    route(f"{_EVENT}/transition", "event-transition", POST=events.transition_event),
    route(f"{_EVENT}/archive", "event-archive", POST=events.archive_event),
    route(f"{_EVENT}/restore", "event-restore", POST=events.restore_event),
    route(f"{_EVENT}/participants", "event-participants", GET=events.list_participants, POST=events.add_participant),
    route(f"{_EVENT}/participants/{{participation_id}}", "event-participant", PATCH=events.update_participant),
    route(f"{_EVENT}/logistics", "event-logistics", GET=events.list_logistics, POST=events.add_logistics),
    route(f"{_EVENT}/logistics/{{item_id}}", "event-logistics-item", PATCH=events.update_logistics),
    route(
        f"{_EVENT}/volunteer-assignments",
        "event-volunteer-assignments",
        GET=retreats.list_assignments,
        POST=retreats.propose_volunteer,
    ),
    route("mission-trips", "mission-trips", GET=missions.list_missions, POST=missions.create_mission),
    route(_TRIP, "mission-trip", GET=missions.get_mission, PATCH=missions.update_mission),
    route(f"{_TRIP}/reschedule", "mission-trip-reschedule", POST=missions.reschedule_mission),
    route(f"{_TRIP}/schedule-changes", "mission-trip-schedule-changes", GET=missions.list_schedule_changes),
    route(f"{_TRIP}/approvals", "mission-trip-approvals", GET=missions.list_approvals, POST=missions.decide_plan),
    route(f"{_TRIP}/school-visits", "mission-trip-school-visits", GET=missions.list_visits, POST=missions.create_visit),
    route(f"{_TRIP}/retreat", "mission-trip-retreat", POST=missions.create_retreat),
    route(
        f"{_TRIP}/operations-pack", "mission-trip-operations-pack", GET=missions.list_packs, POST=missions.prepare_pack
    ),
    route(f"{_TRIP}/operations-pack/{{ticket_id}}/download", "operations-pack-download", GET=missions.download_pack),
    route(f"{_TRIP}/operations-pack/{{ticket_id}}/withdraw", "operations-pack-withdraw", POST=missions.withdraw_pack),
    route("school-visits/{visit_id}", "school-visit", GET=missions.get_visit, PATCH=missions.update_visit),
    route("retreats/{retreat_id}/days", "retreat-days", GET=missions.list_days),
    route(_DAY, "retreat-day", GET=retreats.get_day, PATCH=retreats.update_day),
    route(f"{_DAY}/sessions", "retreat-day-sessions", GET=retreats.list_sessions, POST=retreats.create_session),
    route(
        f"{_DAY}/attendance", "retreat-day-attendance", GET=retreats.list_attendance, POST=retreats.record_attendance
    ),
    route(f"{_DAY}/school-counts", "retreat-day-school-counts", GET=retreats.list_counts, POST=retreats.add_count),
    route(f"{_DAY}/school-counts/{{count_id}}", "retreat-day-school-count", PATCH=retreats.update_count),
    route("retreat-sessions/{session_id}", "retreat-session", GET=retreats.get_session, PATCH=retreats.update_session),
    route(
        "volunteer-assignments/{assignment_id}/confirm",
        "volunteer-assignment-confirm",
        POST=retreats.confirm_volunteer,
    ),
    route(
        "volunteer-assignments/{assignment_id}/release",
        "volunteer-assignment-release",
        POST=retreats.release_volunteer,
    ),
)

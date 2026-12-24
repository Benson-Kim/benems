"""Events, missions and retreats as the API describes them."""

from __future__ import annotations

from apps.missions.api import schemas as s
from apps.missions.domain.programme import AssignmentStatus, EventPhase, EventType, RetreatDayState
from apps.missions.models import FacilitatorAssignment, MissionTrip, ProgrammeEvent, RetreatDay, RetreatSession


def event_response(event: ProgrammeEvent) -> s.EventResponse:
    return s.EventResponse(
        id=event.pk,
        version=event.version,
        type=EventType(event.type),
        title=event.title,
        edition=event.edition,
        phase=EventPhase(event.phase),
        owner_id=event.owner_id,
        local_date=event.local_date,
        local_time=event.local_time,
        timezone=event.timezone,
        venue=event.venue,
        archived_at=event.archived_at,
        archive_reason=event.archive_reason,
        created_at=event.created_at,
        updated_at=event.updated_at,
    )


def mission_response(mission: MissionTrip) -> s.MissionResponse:
    return s.MissionResponse(
        id=mission.pk,
        version=mission.version,
        occurrence_code=mission.occurrence_code,
        cycle_label=mission.cycle_label,
        planned_arrival=mission.planned_arrival,
        planned_departure=mission.planned_departure,
        us_liaison_id=mission.us_liaison_id,
        kenya_coordinator_id=mission.kenya_coordinator_id,
        programme_revision=mission.programme_revision,
        event=event_response(mission.event),
        created_at=mission.created_at,
        updated_at=mission.updated_at,
    )


def day_response(day: RetreatDay) -> s.RetreatDayResponse:
    return s.RetreatDayResponse(
        id=day.pk,
        version=day.version,
        event_id=day.event_id,
        day_number=day.day_number,
        local_date=day.local_date,
        venue=day.venue,
        state=RetreatDayState(day.state),
        created_at=day.created_at,
        updated_at=day.updated_at,
    )


def session_response(session: RetreatSession) -> s.RetreatSessionResponse:
    return s.RetreatSessionResponse(
        id=session.pk,
        version=session.version,
        event_id=session.event_id,
        day_id=session.day_id,
        title=session.title,
        objective=session.objective,
        starts_at=session.starts_at,
        ends_at=session.ends_at,
        created_at=session.created_at,
        updated_at=session.updated_at,
    )


def assignment_response(assignment: FacilitatorAssignment) -> s.FacilitatorAssignmentResponse:
    return s.FacilitatorAssignmentResponse(
        id=assignment.pk,
        version=assignment.version,
        session_id=assignment.session_id,
        facilitator_id=assignment.facilitator_id,
        status=AssignmentStatus(assignment.status),
        created_at=assignment.created_at,
        updated_at=assignment.updated_at,
    )

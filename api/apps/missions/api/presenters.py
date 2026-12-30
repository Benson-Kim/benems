"""Turns what the services return into responses."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from apps.missions.api.schemas import events as es
from apps.missions.api.schemas import missions as ms
from apps.missions.api.schemas import retreats as rs
from apps.missions.domain.enums import Attendance, PrimaryGroup
from apps.missions.selectors import queries as q


def _from[M: BaseModel](schema: type[M], source: object, **extra: Any) -> M:
    """The fields of ``schema`` that ``source`` has by the same name, and the ones given."""
    names = schema.model_fields.keys() - extra.keys()
    return schema(**{name: getattr(source, name) for name in names}, **extra)


def _event_extra(view: q.EventView) -> dict[str, Any]:
    return {
        "owner_name": view.owner_name,
        "can_edit": view.can_edit,
        "can_record": view.can_record,
        "allowed_commands": view.allowed_commands,
        "completable_from": view.completable_from,
    }


def event(view: q.EventView) -> es.EventResponse:
    return _from(es.EventResponse, view.event, **_event_extra(view))


def participant(view: q.ParticipantView) -> es.ParticipantResponse:
    return _from(es.ParticipantResponse, view.person, member_name=view.member_name)


def logistics(view: q.LogisticsView) -> es.LogisticsResponse:
    return _from(es.LogisticsResponse, view.item, responsible_name=view.responsible_name)


def school_option(option: q.SchoolOption) -> es.SchoolOptionResponse:
    return _from(es.SchoolOptionResponse, option)


def _trip_extra(view: q.TripView) -> dict[str, Any]:
    trip = view.trip
    return {
        **_event_extra(view.base),
        "occurrence_code": trip.occurrence_code,
        "cycle_label": trip.cycle_label,
        "cycle_year": trip.cycle_year,
        "us_liaison_id": trip.us_liaison_id,
        "us_liaison_name": view.us_liaison_name,
        "kenya_coordinator_id": trip.kenya_coordinator_id,
        "kenya_coordinator_name": view.kenya_coordinator_name,
    }


def mission_summary(view: q.TripView) -> ms.MissionSummary:
    return _from(ms.MissionSummary, view.base.event, **_trip_extra(view))


def approval(decision: object) -> ms.ApprovalResponse:
    return _from(ms.ApprovalResponse, decision)


def _plan(view: q.PlanView) -> ms.PlanResponse:
    return ms.PlanResponse(
        readiness=view.readiness,
        unmet=view.unmet,
        approvals=[
            ms.ApprovalStatusResponse(
                category=one.category,
                current=approval(one.current) if one.current else None,
                previous=approval(one.previous) if one.previous else None,
                can_decide=one.can_decide,
            )
            for one in view.decisions
        ],
        retreat_id=view.retreat_id,
    )


def mission(view: q.MissionView) -> ms.MissionResponse:
    return _from(
        ms.MissionResponse,
        view.trip.base.event,
        **_trip_extra(view.trip),
        plan=_plan(view.plan) if view.plan else None,
        can_reschedule=view.can_reschedule,
        can_plan_counts=view.can_plan_counts,
        can_export=view.can_export,
    )


def schedule_change(change: object) -> ms.ScheduleChangeResponse:
    return _from(ms.ScheduleChangeResponse, change)


def pack(view: q.PackView) -> ms.PackResponse:
    return _from(ms.PackResponse, view.pack, is_open=view.is_open)


def visit(view: q.VisitView) -> ms.VisitResponse:
    details = view.visit
    return _from(
        ms.VisitResponse,
        view.base.event,
        **_event_extra(view.base),
        school_id=details.school_id,
        school_name=view.school_name,
        contact_member_id=details.contact_member_id,
        contact_name=view.contact_name,
        confirmation=details.confirmation,
        confirmation_reference=details.confirmation_reference,
        planned_count=details.planned_count,
        actual_count=details.actual_count,
        can_plan_counts=view.can_plan_counts,
    )


def day(view: q.DayView) -> rs.RetreatDayResponse:
    return _from(
        rs.RetreatDayResponse,
        view.day,
        retreat=_from(rs.RetreatHeading, view.retreat),
        can_edit=view.can_edit,
        can_record=view.can_record,
        can_plan_counts=view.can_plan_counts,
    )


def session(view: q.SessionView) -> rs.RetreatSessionResponse:
    return _from(
        rs.RetreatSessionResponse,
        view.session,
        retreat=_from(rs.RetreatHeading, view.retreat),
        day=_from(rs.SessionDayHeading, view.day),
        owner_name=view.owner_name,
        can_edit=view.can_edit,
    )


def attendance(view: q.AttendanceView) -> rs.AttendanceResponse:
    person = view.person
    return rs.AttendanceResponse(
        participation_id=person.pk,
        member_id=person.member_id,
        member_name=view.member_name,
        group=PrimaryGroup(person.group),
        attendance=Attendance(view.entry.attendance) if view.entry else Attendance.NOT_RECORDED,
        version=view.entry.version if view.entry else None,
    )


def school_count(view: q.CountView) -> rs.SchoolCountResponse:
    return _from(rs.SchoolCountResponse, view.count, school_name=view.school_name, custodian_name=view.custodian_name)


def assignment(view: q.AssignmentView) -> rs.AssignmentResponse:
    return _from(
        rs.AssignmentResponse,
        view.assignment,
        member_name=view.member_name,
        place=view.place,
        can_edit=view.can_edit,
    )

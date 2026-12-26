"""What erasing a person does to events, retreats and operations packs.

Events name the people who work on them by id, so erasing a team member's own record is enough there. Free text is
searched for the person, and a pack that names them is withdrawn, because it holds their name itself."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from django.db.models import Q, QuerySet
from django.utils import timezone

from apps.missions.models import LogisticsItem, OperationsPackTicket, ProgrammeEvent, RetreatDay, RetreatSession
from apps.platform.records import NEXT_REVISION
from apps.platform.services.personal_data import (
    ANY_KIND,
    ERASED_TEXT,
    PersonalData,
    Subject,
    erased_if_set,
    mentioning,
    registry,
)

_PROGRAMME_DATE = "Says when part of the programme takes place, not who takes part"
_CODE = "A code of the organization's own, never a name"
_REFERENCE = "Points at a list the school keeps; its format leaves no room for a name"

_packs_mentioning = mentioning(OperationsPackTicket, "purpose", "snapshot_json")


def _emptied(names: Mapping[str, Any]) -> dict[str, Any]:
    return {**names, **NEXT_REVISION}


def _packs_of_or_about(subject: Subject) -> QuerySet[OperationsPackTicket]:
    about = _packs_mentioning(subject).values("pk")
    return OperationsPackTicket.objects.filter(Q(requested_by_id=subject.subject_id) | Q(pk__in=about)).order_by("pk")


registry.declare(
    PersonalData(
        "missions.ProgrammeEvent",
        rows={ANY_KIND: mentioning(ProgrammeEvent, "title", "edition", "venue", "outcome", "archive_reason")},
        erase=_emptied(
            {
                "title": ERASED_TEXT,
                "edition": erased_if_set("edition"),
                "venue": erased_if_set("venue"),
                "outcome": erased_if_set("outcome"),
                "archive_reason": erased_if_set("archive_reason"),
            }
        ),
        keep={
            "scope_kind": "Always the same word",
            "starts_on": _PROGRAMME_DATE,
            "ends_on": _PROGRAMME_DATE,
            "actual_date": _PROGRAMME_DATE,
            "time_zone": "The name of a time zone",
        },
    ),
    PersonalData("missions.MissionTripProfile", keep={"occurrence_code": _CODE, "cycle_label": _CODE}),
    PersonalData("missions.SchoolVisitProfile", keep={"confirmation_reference": _CODE}),
    PersonalData(
        "missions.RetreatDay",
        rows={ANY_KIND: mentioning(RetreatDay, "venue")},
        erase=_emptied({"venue": erased_if_set("venue")}),
        keep={"scope_kind": "Always the same word", "local_date": _PROGRAMME_DATE},
    ),
    PersonalData(
        "missions.RetreatSession",
        rows={ANY_KIND: mentioning(RetreatSession, "title", "objective")},
        erase=_emptied({"title": ERASED_TEXT, "objective": erased_if_set("objective")}),
        keep={"scope_kind": "Always the same word"},
    ),
    PersonalData("missions.EventParticipation"),
    PersonalData("missions.VolunteerAssignment"),
    PersonalData("missions.RetreatDayAttendance"),
    PersonalData("missions.SchoolCohortDayCount", keep={"roster_reference": _REFERENCE}),
    PersonalData(
        "missions.LogisticsItem",
        rows={ANY_KIND: mentioning(LogisticsItem, "label", "unit")},
        erase=_emptied({"label": ERASED_TEXT, "unit": erased_if_set("unit")}),
    ),
    PersonalData("missions.PlanApproval", keep={"programme_digest": "A fingerprint of the plan"}),
    PersonalData(
        "missions.ScheduleChange",
        keep={"from_value": "A date, a time or a phase", "to_value": "A date, a time or a phase"},
    ),
    PersonalData("missions.ProgrammeReminderIntent"),
    PersonalData(
        "missions.OperationsPackTicket",
        rows={"user": _packs_of_or_about, ANY_KIND: _packs_mentioning},
        erase={
            "purpose": ERASED_TEXT,
            "snapshot_json": lambda pack: {},
            "revoked_at": lambda pack: pack.revoked_at or timezone.now(),
        },
    ),
)

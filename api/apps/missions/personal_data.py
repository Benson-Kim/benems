from __future__ import annotations

from apps.platform.services.personal_data import PersonalData, registry

_CODE = "A fixed code"
_EVENT = "Describes an event, day or session, not a person"

registry.declare(
    PersonalData(
        "missions.ProgrammeEvent",
        keep={
            "scope_kind": _CODE,
            "title": _EVENT,
            "edition": _EVENT,
            "local_date": _EVENT,
            "timezone": _EVENT,
            "venue": _EVENT,
            "archive_reason": _EVENT,
        },
    ),
    PersonalData(
        "missions.MissionTrip",
        keep={
            "event_type": _CODE,
            "occurrence_code": _EVENT,
            "cycle_label": _EVENT,
            "planned_arrival": _EVENT,
            "planned_departure": _EVENT,
        },
    ),
    PersonalData("missions.RetreatDay", keep={"scope_kind": _CODE, "local_date": _EVENT, "venue": _EVENT}),
    PersonalData("missions.RetreatSession", keep={"scope_kind": _CODE, "title": _EVENT, "objective": _EVENT}),
)

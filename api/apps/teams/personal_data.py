from __future__ import annotations

from apps.platform.services.personal_data import ERASED_TEXT, PersonalData, registry
from apps.teams.models import TeamMember

_WORK = "Describes work, not a person"
_HISTORY = "Append-only history of a task; holds states and profile ids, and why the work moved"

registry.declare(
    PersonalData(
        "teams.TeamMember",
        rows={"user": lambda subject: TeamMember.objects.filter(user_id=subject.subject_id)},
        erase={
            "name": ERASED_TEXT,
            "archive_reason": lambda member: ERASED_TEXT if member.archive_reason else "",
            # An edit prepared before the erasure is then refused, instead of writing the name back.
            "version": lambda member: member.version + 1,
        },
        keep={"active_until": "A last day on the team, which names nobody"},
    ),
    PersonalData(
        "teams.Task",
        keep={
            "title": _WORK,
            "description": _WORK,
            "state_reason": _WORK,
            "event_kind": "A fixed code",
            "due": "A deadline",
        },
    ),
    PersonalData("teams.TaskChange", keep={"from_value": _HISTORY, "to_value": _HISTORY, "reason": _HISTORY}),
)

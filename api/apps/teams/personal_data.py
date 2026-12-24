"""What erasing a person does to member, duty and task records.

A team member is a person of their own kind. Erasing the account linked to one leaves the member's record alone,
because the two can be under separate legal holds."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any

from django.db.models import Q, QuerySet
from django.utils import timezone

from apps.platform.services.personal_data import (
    ANY_KIND,
    ERASED_TEXT,
    PersonalData,
    Subject,
    mentioning,
    registry,
)
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.teams.models import DutyAssignment, Task, TaskChange, TeamMember, TeamMemberVolunteerRole

TEAM_MEMBER = "team_member"
_WORK_DATE = "Says when work was held or due, not who did it"

_changes_mentioning = mentioning(TaskChange, "reason")


def load_team_member(member_id: uuid.UUID) -> Subject | None:
    with rls_transaction(SYSTEM_CONTEXT):
        member = TeamMember.objects.filter(pk=member_id).first()
        if member is None:
            return None
        duty_ids = DutyAssignment.objects.filter(member=member).values_list("pk", flat=True)
        task_ids = Task.objects.filter(owner=member).values_list("pk", flat=True)
        records = frozenset([*duty_ids, *task_ids])
    return Subject(TEAM_MEMBER, member.pk, identifiers=frozenset(), records=records)


def _text_or_empty(name: str) -> Callable[[Any], str]:
    """Keeps an empty field empty, so records without a note do not gain one."""
    return lambda record: ERASED_TEXT if getattr(record, name) else ""


def _written(changes: QuerySet[TaskChange]) -> QuerySet[TaskChange]:
    """History takes no other change, so a row with nothing left to erase must not be written again."""
    return changes.exclude(reason__in=["", ERASED_TEXT])


def _changes_by_or_about(subject: Subject) -> QuerySet[TaskChange]:
    about = _changes_mentioning(subject).values("pk")
    return _written(TaskChange.objects.filter(Q(actor_user_id=subject.subject_id) | Q(pk__in=about))).order_by("pk")


registry.subject_kind(TEAM_MEMBER, load_team_member)
registry.declare(
    PersonalData(
        "teams.TeamMember",
        rows={TEAM_MEMBER: lambda subject: TeamMember.objects.filter(pk=subject.subject_id)},
        erase={
            "name": ERASED_TEXT,
            "name_key": lambda member: f"erased-{member.pk.hex}",
            "county": "",
            "since": None,
            "active_until": None,
            "on_leave": False,
            "user": None,
            "graduate_id": None,
            "archived_at": lambda member: member.archived_at or timezone.now(),
            "archive_reason": ERASED_TEXT,
        },
    ),
    PersonalData(
        "teams.TeamMemberVolunteerRole",
        rows={TEAM_MEMBER: lambda subject: TeamMemberVolunteerRole.objects.filter(member_id=subject.subject_id)},
        delete_rows=True,
    ),
    PersonalData("teams.DutyAssignment", keep={"from_date": _WORK_DATE, "until_date": _WORK_DATE}),
    PersonalData(
        "teams.Task",
        rows={ANY_KIND: mentioning(Task, "title", "description", "archive_reason", "graduate_id")},
        erase={
            "title": ERASED_TEXT,
            "description": _text_or_empty("description"),
            "archive_reason": _text_or_empty("archive_reason"),
        },
        keep={"due_date": _WORK_DATE},
    ),
    PersonalData("teams.TaskCollaborator"),
    PersonalData(
        "teams.TaskChange",
        rows={
            "user": _changes_by_or_about,
            ANY_KIND: lambda subject: _written(_changes_mentioning(subject)),
        },
        erase={"reason": ERASED_TEXT},
        keep={
            "from_value": "A task state or a record id",
            "to_value": "A task state or a record id",
        },
    ),
)

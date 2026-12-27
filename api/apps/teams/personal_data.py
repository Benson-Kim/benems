"""What erasing a person does to member, duty and task records.

A team member is a person of their own kind. Erasing the account linked to one leaves the member's record alone,
because the two can be under separate legal holds."""

from __future__ import annotations

import uuid
from itertools import chain

from django.db.models import Q, QuerySet
from django.utils import timezone

from apps.beneficiaries.personal_data import named_by_id_alone
from apps.beneficiaries.services.sealed_text import SUBJECT_KIND as BENEFICIARY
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
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.teams.models import DutyAssignment, Task, TaskChange, TaskCollaborator, TeamMember, TeamMemberVolunteerRole

TEAM_MEMBER = "team_member"
_WORK_DATE = "Says when work was held or due, not who did it"

_changes_mentioning = mentioning(TaskChange, "reason")


def load_team_member(member_id: uuid.UUID) -> Subject | None:
    with rls_transaction(SYSTEM_CONTEXT):
        member = TeamMember.objects.filter(pk=member_id).first()
        if member is None:
            return None
        about_them = (
            DutyAssignment.objects.filter(member=member),
            DutyAssignment.objects.filter(handover_to_member=member),
            Task.objects.filter(owner=member),
            TaskCollaborator.objects.filter(member=member),
        )
        records = frozenset(chain.from_iterable(rows.values_list("pk", flat=True) for rows in about_them))
    return Subject(TEAM_MEMBER, member.pk, identifiers=frozenset(), records=records)


def _written(changes: QuerySet[TaskChange]) -> QuerySet[TaskChange]:
    """History takes no other change, so a row with nothing left to erase must not be written again."""
    return changes.exclude(reason__in=["", ERASED_TEXT])


def _changes_by_or_about(subject: Subject) -> QuerySet[TaskChange]:
    about = _changes_mentioning(subject).values("pk")
    return _written(TaskChange.objects.filter(Q(actor_user_id=subject.subject_id) | Q(pk__in=about))).order_by("pk")


def _changes_of_a_graduate(subject: Subject) -> QuerySet[TaskChange]:
    """History of the tasks among their records. By now the tasks themselves may no longer say whom they were about."""
    about = _changes_mentioning(subject).values("pk")
    return _written(TaskChange.objects.filter(Q(task_id__in=subject.records) | Q(pk__in=about))).order_by("pk")


registry.subject_kind(TEAM_MEMBER, load_team_member)
named_by_id_alone(Task, by="graduate_id")
registry.declare(
    PersonalData(
        "teams.TeamMember",
        rows={
            TEAM_MEMBER: lambda subject: TeamMember.objects.filter(pk=subject.subject_id),
            BENEFICIARY: lambda subject: TeamMember.objects.filter(graduate_id=subject.subject_id),
        },
        # A graduate on the team is a member in their own right, so only the link to them goes.
        erase_for={BENEFICIARY: {"graduate_id": None, **NEXT_REVISION}},
        erase={
            "name": ERASED_TEXT,
            "name_key": lambda member: f"erased-{member.pk.hex}",
            "county": "",
            "since": None,
            "active_until": None,
            "on_leave": False,
            "user": None,
            "last_user": None,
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
            "description": erased_if_set("description"),
            "archive_reason": erased_if_set("archive_reason"),
            "graduate_id": None,
        },
        keep={"due_date": _WORK_DATE},
    ),
    PersonalData("teams.TaskCollaborator"),
    PersonalData(
        "teams.TaskChange",
        rows={
            "user": _changes_by_or_about,
            BENEFICIARY: _changes_of_a_graduate,
            ANY_KIND: lambda subject: _written(_changes_mentioning(subject)),
        },
        erase={"reason": ERASED_TEXT},
        keep={
            "from_value": "A task state or a record id",
            "to_value": "A task state or a record id",
        },
    ),
)

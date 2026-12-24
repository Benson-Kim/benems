"""Rules for members, duties and tasks: plain functions of the values passed in.

Every rule that depends on the time takes ``now`` or ``today``. A last day on the team is a calendar day where
the organization works, so ``organization_date`` turns a moment into that day.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from apps.platform.domain.errors import ValidationError
from apps.platform.domain.text import normalize_label
from apps.teams.domain.enums import DutyPeriod, DutyScopeType, TaskCommand, TaskState, TeamMemberStatus
from apps.teams.domain.errors import MemberUnavailableError, TaskMoveDeniedError, TaskMoveError

ORGANIZATION_TIME_ZONE = ZoneInfo("Africa/Nairobi")
MAX_NAME = 150
MAX_COUNTY = 128
MAX_TITLE = 120
MAX_DESCRIPTION = 500
MAX_REASON = 500
MAX_COLLABORATORS = 50


def organization_date(now: datetime) -> date:
    return now.astimezone(ORGANIZATION_TIME_ZONE).date()


# --- Members --------------------------------------------------------------------------------------


def clean_member_name(name: str) -> str:
    cleaned = normalize_label(name)
    if len(cleaned.split()) < 2:
        raise ValidationError("Enter the member's first and last name.")
    if len(cleaned) > MAX_NAME:
        raise ValidationError(f"Keep the name to {MAX_NAME} characters or fewer.")
    return cleaned


def check_member_dates(since: date | None, active_until: date | None) -> None:
    if since is not None and active_until is not None and active_until < since:
        raise ValidationError("Active until cannot be before the date they joined.")


@dataclass(frozen=True, slots=True)
class MemberFacts:
    is_archived: bool
    active_until: date | None
    on_leave: bool = False

    def has_ended(self, today: date) -> bool:
        return self.active_until is not None and self.active_until < today

    def takes_work(self, today: date) -> bool:
        """Whether a duty or task may be given to them. Someone on leave keeps their place on the team."""
        return not self.is_archived and not self.has_ended(today)

    def status(self, today: date) -> TeamMemberStatus:
        if self.is_archived or self.has_ended(today):
            return TeamMemberStatus.INACTIVE
        return TeamMemberStatus.ON_LEAVE if self.on_leave else TeamMemberStatus.ACTIVE


def check_takes_work(members: Iterable[MemberFacts | None], today: date) -> None:
    if not all(member is not None and member.takes_work(today) for member in members):
        raise MemberUnavailableError()


# --- Duties ---------------------------------------------------------------------------------------


def check_duty_scope(scope_type: DutyScopeType, scope_id: uuid.UUID | None) -> None:
    if (scope_type == DutyScopeType.ORGANIZATION) != (scope_id is None):
        raise ValidationError("An organization-wide duty names no scope; an event or school duty names one.")


def check_duty_dates(from_date: date | None, until_date: date | None) -> None:
    if from_date is not None and until_date is not None and until_date < from_date:
        raise ValidationError("A duty cannot end before it starts.")


def duty_period(from_date: date | None, until_date: date | None, today: date) -> DutyPeriod:
    if until_date is not None and until_date < today:
        return DutyPeriod.PAST
    return DutyPeriod.UPCOMING if from_date is not None and from_date > today else DutyPeriod.CURRENT


def handover_start(until_date: date) -> date:
    """The next person starts the day after, so the duty is never held twice or by nobody."""
    if until_date == date.max:
        raise ValidationError("Choose an earlier last day.")
    return until_date + timedelta(days=1)


# --- Tasks ----------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Move:
    sources: frozenset[TaskState]
    target: TaskState
    needs_reason: bool = False


MOVES: Mapping[TaskCommand, Move] = {
    TaskCommand.START: Move(frozenset({TaskState.TODO, TaskState.BLOCKED}), TaskState.IN_PROGRESS),
    TaskCommand.BLOCK: Move(frozenset({TaskState.TODO, TaskState.IN_PROGRESS}), TaskState.BLOCKED, needs_reason=True),
    TaskCommand.COMPLETE: Move(frozenset({TaskState.TODO, TaskState.IN_PROGRESS}), TaskState.DONE),
    TaskCommand.CANCEL: Move(
        frozenset({TaskState.TODO, TaskState.IN_PROGRESS, TaskState.BLOCKED}), TaskState.CANCELLED, needs_reason=True
    ),
    TaskCommand.REOPEN: Move(frozenset({TaskState.DONE, TaskState.CANCELLED}), TaskState.TODO, needs_reason=True),
}
CLOSED_STATES = frozenset({TaskState.DONE, TaskState.CANCELLED})
# Dropping a task or opening it again changes what was agreed, so it stays with whoever runs the work.
PARTICIPANT_COMMANDS = frozenset({TaskCommand.START, TaskCommand.BLOCK, TaskCommand.COMPLETE})
PARTICIPANT_POLICY = "pol.team.task.participate.v1"


def move_task(state: TaskState, command: TaskCommand, reason: str) -> TaskState:
    move = MOVES[command]
    if state not in move.sources:
        raise TaskMoveError(f"A task that is {state.lower().replace('_', ' ')} cannot be changed that way.")
    if move.needs_reason and not reason.strip():
        raise ValidationError("Give a reason for this change.")
    return move.target


def check_task(
    *,
    owner_id: uuid.UUID,
    collaborator_ids: Iterable[uuid.UUID],
    required_for_event: bool,
    event_id: uuid.UUID | None,
    session_id: uuid.UUID | None,
) -> None:
    people = list(collaborator_ids)
    if len(set(people)) != len(people):
        raise ValidationError("List each collaborator once.")
    if len(people) > MAX_COLLABORATORS:
        raise ValidationError(f"A task has at most {MAX_COLLABORATORS} collaborators.")
    if owner_id in people:
        raise ValidationError("The owner is already on the task; choose other members as collaborators.")
    if session_id is not None and event_id is None:
        raise ValidationError("Name the event that the retreat session belongs to.")
    if required_for_event and event_id is None:
        raise ValidationError("Link an event before marking the task as required for it.")


def is_overdue(state: TaskState, due_date: date | None, today: date) -> bool:
    return due_date is not None and due_date < today and state not in CLOSED_STATES


@dataclass(frozen=True, slots=True)
class ParticipantFacts:
    """The caller's own member record, when they own the task or collaborate on it, and their live roles."""

    member: MemberFacts
    live_roles: frozenset[str]


@dataclass(frozen=True, slots=True)
class Authority:
    """On whose behalf a change was allowed, as the audit log records it."""

    role: str
    policy_id: str
    as_participant: bool = False


def decide_task_transition_authority(
    command: TaskCommand, *, manager: Authority | None, participant: ParticipantFacts | None, today: date
) -> Authority:
    """On whose authority the task moves; raises when the caller has none.

    ``manager`` is set when policy lets the caller run the task's scope. Somebody with several live roles is
    always recorded under the same one."""
    if manager is not None:
        return manager
    if (
        command in PARTICIPANT_COMMANDS
        and participant is not None
        and participant.member.takes_work(today)
        and participant.live_roles
    ):
        return Authority(min(participant.live_roles), PARTICIPANT_POLICY, as_participant=True)
    if command not in PARTICIPANT_COMMANDS:
        raise TaskMoveDeniedError("Only a coordinator can cancel or reopen a task.")
    raise TaskMoveDeniedError()

"""Refusals specific to members, duties and tasks. Each carries the HTTP status of its base class."""

from __future__ import annotations

from apps.platform.domain.errors import ConflictError, PermissionDeniedError


class DuplicateMemberNameError(ConflictError):
    code = "team_member_name_taken"
    default_message = "A team member with that name is already on the current list."


class DuplicateGraduateError(ConflictError):
    code = "team_member_graduate_taken"
    default_message = "That graduate is already linked to another team member."


class MemberArchivedError(ConflictError):
    code = "team_member_archived"
    default_message = "This team member is archived. Restore them first."


class MemberNotArchivedError(ConflictError):
    code = "team_member_not_archived"
    default_message = "This team member is not archived."


class MemberInUseError(ConflictError):
    code = "team_member_in_use"
    default_message = "This team member still appears in duties or tasks, so the record must stay."


class MemberHeldError(ConflictError):
    code = "team_member_on_hold"
    default_message = "This team member is under a legal hold and cannot be deleted."


class MemberUnavailableError(ConflictError):
    code = "team_member_unavailable"
    default_message = "Duties and tasks can only be given to active team members."


class AccountLinkError(ConflictError):
    code = "team_member_account"
    default_message = "That account cannot be linked to this team member."


class DutyHandedOverError(ConflictError):
    code = "duty_handed_over"
    default_message = "This duty has been handed over and can no longer change."


class TaskClosedError(ConflictError):
    code = "task_closed"
    default_message = "Reopen this task before changing it."


class TaskArchivedError(ConflictError):
    code = "task_archived"
    default_message = "This task is archived. Restore it first."


class TaskNotArchivedError(ConflictError):
    code = "task_not_archived"
    default_message = "This task is not archived."


class TaskMoveError(ConflictError):
    code = "task_move_refused"
    default_message = "The task cannot be changed that way."


class TaskMoveDeniedError(PermissionDeniedError):
    default_message = "Only the people on this task, or a coordinator, can change its progress."

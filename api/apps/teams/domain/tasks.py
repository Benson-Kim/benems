"""Task states, the moves between them, and who may make a move."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from apps.platform.domain.errors import ConflictError, ValidationError

MAX_TITLE = 120
MAX_TEXT = 500


class TaskState(StrEnum):
    TODO = "TODO"
    IN_PROGRESS = "IN_PROGRESS"
    BLOCKED = "BLOCKED"
    DONE = "DONE"
    CANCELLED = "CANCELLED"


class TaskCommand(StrEnum):
    START = "START"
    BLOCK = "BLOCK"
    COMPLETE = "COMPLETE"
    CANCEL = "CANCEL"
    REOPEN = "REOPEN"


@dataclass(frozen=True, slots=True)
class Move:
    sources: frozenset[TaskState]
    target: TaskState
    needs_reason: bool


def _move(target: TaskState, *sources: TaskState, needs_reason: bool = False) -> Move:
    return Move(frozenset(sources), target, needs_reason)


MOVES: Mapping[TaskCommand, Move] = {
    TaskCommand.START: _move(TaskState.IN_PROGRESS, TaskState.TODO, TaskState.BLOCKED),
    TaskCommand.BLOCK: _move(TaskState.BLOCKED, TaskState.TODO, TaskState.IN_PROGRESS, needs_reason=True),
    TaskCommand.COMPLETE: _move(TaskState.DONE, TaskState.TODO, TaskState.IN_PROGRESS),
    TaskCommand.CANCEL: _move(
        TaskState.CANCELLED, TaskState.TODO, TaskState.IN_PROGRESS, TaskState.BLOCKED, needs_reason=True
    ),
    TaskCommand.REOPEN: _move(TaskState.TODO, TaskState.DONE, TaskState.CANCELLED, needs_reason=True),
}
CLOSED_STATES = frozenset({TaskState.DONE, TaskState.CANCELLED})

# Whether someone who manages the task's event (or the organization) may move a task assigned to others.
COORDINATORS_MOVE_OTHERS_TASKS = True


def next_state(state: TaskState, command: TaskCommand, reason: str) -> TaskState:
    move = MOVES[command]
    if state not in move.sources:
        raise ConflictError(f"A task that is {state.lower().replace('_', ' ')} cannot be changed that way.")
    if move.needs_reason and not reason:
        raise ValidationError("Give a reason for this change.")
    return move.target


def may_move_task(*, is_participant: bool, manages_scope: bool) -> bool:
    return is_participant or (manages_scope and COORDINATORS_MOVE_OTHERS_TASKS)

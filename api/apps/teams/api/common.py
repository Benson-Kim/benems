"""What every team view shares: request limits and the check a replayed write passes."""

from __future__ import annotations

import json
import uuid
from typing import Any

from django.http import HttpRequest
from django.utils import timezone

from apps.identity.api.decorators import ReplayGuard, current_user, rate_limited
from apps.identity.domain.policy import Action
from apps.platform.http.body import read_json_body
from apps.teams.domain.enums import TaskCommand
from apps.teams.services import replays

TAG = "teams"
MINUTE = 60


def _sender(request: HttpRequest) -> str:
    return str(current_user(request).pk)


team_reads = rate_limited("teams:read", 240, MINUTE, _sender)
team_writes = rate_limited("teams:write", 120, MINUTE, _sender)
privileged_writes = rate_limited("teams:privileged-write", 30, MINUTE, _sender)


def member_replay(action: Action = Action.TEAM_MANAGE) -> ReplayGuard:
    def guard(request: HttpRequest, body: Any, **_: Any) -> None:
        replays.confirm_member_replay(
            current_user(request),
            uuid.UUID(body["id"]),
            action,
            shows_account=body.get("user_id") is not None,
            now=timezone.now(),
        )

    return guard


def deletion_replay(request: HttpRequest, body: Any, *, member_id: uuid.UUID, **_: Any) -> None:
    replays.confirm_deletion_replay(current_user(request), member_id, now=timezone.now())


def duty_replay(request: HttpRequest, body: Any, **_: Any) -> None:
    replays.confirm_duty_replay(current_user(request), uuid.UUID(body["id"]), now=timezone.now())


def handover_replay(request: HttpRequest, body: Any, *, duty_id: uuid.UUID, **_: Any) -> None:
    replays.confirm_duty_replay(current_user(request), duty_id, now=timezone.now())


def task_replay(request: HttpRequest, body: Any, **_: Any) -> None:
    replays.confirm_task_replay(current_user(request), uuid.UUID(body["id"]), now=timezone.now())


def transition_replay(request: HttpRequest, body: Any, *, task_id: uuid.UUID, **_: Any) -> None:
    """The request is the one that was answered before, so it still names the step that was taken."""
    command = TaskCommand(json.loads(read_json_body(request))["command"])
    replays.confirm_task_replay(current_user(request), task_id, command=command, now=timezone.now())

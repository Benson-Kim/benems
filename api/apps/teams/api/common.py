"""What every team view shares: request limits and the check a repeated deletion passes."""

from __future__ import annotations

import uuid
from typing import Any

from django.http import HttpRequest
from django.utils import timezone

from apps.identity.api.decorators import current_user, rate_limited
from apps.teams.services import replays

TAG = "teams"
MINUTE = 60


def _sender(request: HttpRequest) -> str:
    return str(current_user(request).pk)


team_reads = rate_limited("teams:read", 240, MINUTE, _sender)
team_writes = rate_limited("teams:write", 120, MINUTE, _sender)
privileged_writes = rate_limited("teams:privileged-write", 30, MINUTE, _sender)


def deletion_replay(request: HttpRequest, body: Any, *, member_id: uuid.UUID, **_: Any) -> None:
    replays.confirm_deletion_replay(current_user(request), member_id, now=timezone.now())

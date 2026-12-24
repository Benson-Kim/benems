"""What every scholarship view shares: request limits and the check a replayed write passes."""

from __future__ import annotations

import uuid
from typing import Any

from django.http import HttpRequest
from django.utils import timezone

from apps.identity.api.decorators import ReplayGuard, current_user, rate_limited
from apps.scholarships.services.replays import confirm_cycle_replay, confirm_replay

TAG = "scholarships"
PORTAL_TAG = "scholarship-portal"

MINUTE = 60
HOUR = 3600


def _sender(request: HttpRequest) -> str:
    return str(current_user(request).pk)


staff_writes = rate_limited("scholarships:staff-write", 120, MINUTE, _sender)
staff_searches = rate_limited("scholarships:staff-search", 240, MINUTE, _sender)
portal_reads = rate_limited("scholarships:portal-read", 240, MINUTE, _sender)
portal_writes = rate_limited("scholarships:portal-write", 60, HOUR, _sender)


def case_replay(field: str = "id", *, as_graduate: bool = False) -> ReplayGuard:
    """Check a replay against the application that ``field`` of the stored response names."""

    def guard(request: HttpRequest, body: Any, **_: Any) -> None:
        user = current_user(request)
        confirm_replay(user, uuid.UUID(body[field]), as_graduate=as_graduate, now=timezone.now())

    return guard


def cycle_replay(request: HttpRequest, body: Any, **_: Any) -> None:
    confirm_cycle_replay(current_user(request), uuid.UUID(body["id"]), now=timezone.now())


def recusal_replay(request: HttpRequest, body: Any, **_: Any) -> None:
    user = current_user(request)
    confirm_replay(
        user,
        uuid.UUID(body["application_id"]),
        is_own_recusal=str(user.pk) in (body.get("reviewer_id"), body.get("user_id")),
        now=timezone.now(),
    )

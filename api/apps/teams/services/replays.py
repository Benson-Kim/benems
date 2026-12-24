"""Whether a deletion may be confirmed again to a retry of the same request."""

from __future__ import annotations

import uuid
from datetime import datetime

from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.teams.services.context import MEMBER, finish, hold, writing


def confirm_deletion_replay(user: AppUser, member_id: uuid.UUID, *, now: datetime) -> None:
    """The member is gone, so only the right to delete them can be asked for again."""
    with writing(user, now) as caller:
        hold(caller)
        finish(caller, caller.authorize(Action.TEAM_DELETE), "team.replay", MEMBER, member_id, {}, reads=())

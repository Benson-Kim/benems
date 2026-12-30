"""Whether somebody reading an allocation is shown the name of the schoolchild it is for, or only the code.

Finance reads students with system rights, so without this rule an allocation would name a child to people who cannot
find that child anywhere else.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from apps.finance.ports import StudentSnapshot
from apps.finance.services.context import event_scope
from apps.identity.domain.policy import RULES, Action, AuthorizationContext, evaluate_policy
from apps.identity.models import AppUser
from apps.identity.services.authorization import load_actor
from apps.schools.services.access import reach_of


class ChildNames:
    """One reader, under the grant they act with. Each event is decided once."""

    def __init__(self, reader: AppUser, now: datetime) -> None:
        self._actor = load_actor(reader)
        self._schools = reach_of(reader, RULES[Action.BENEFICIARY_VIEW].roles, now)
        self._now = now
        self._drafts: dict[uuid.UUID, bool] = {}

    def may_read(self, student: StudentSnapshot, event_id: uuid.UUID) -> bool:
        """Somebody who opens the child's record, or who drafts this event's allocations and so finds the child."""
        return not student.is_child or self._schools.covers(student.school_id) or self._drafts_for(event_id)

    def _drafts_for(self, event_id: uuid.UUID) -> bool:
        if event_id not in self._drafts:
            context = AuthorizationContext(now=self._now, required_scope=event_scope(event_id))
            self._drafts[event_id] = evaluate_policy(self._actor, Action.ALLOCATION_EDIT, context).allowed
        return self._drafts[event_id]

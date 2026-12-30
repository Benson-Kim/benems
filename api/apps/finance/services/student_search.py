"""Finding the one student or schoolchild an allocation is for. Nobody is given the whole list."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime

from apps.finance.adapters import Gateways
from apps.finance.ports import StudentChoice
from apps.finance.services.context import STUDENT, reading
from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.identity.services.authorization import acting_role
from apps.platform.domain.errors import NotFoundError, ValidationError
from apps.platform.services.audit import record_audit_event

MIN_LETTERS = 3
MAX_FOUND = 20


def find_students(user: AppUser, event_id: uuid.UUID, search: str, *, now: datetime) -> Sequence[StudentChoice]:
    """For whoever drafts this event's allocations, by part of a name or by one whole code. A record that cannot
    be named is left out without a word."""
    with reading(user, now) as caller:
        decision = caller.authorize(Action.ALLOCATION_EDIT, event_id=event_id)
        if event_id not in Gateways.events.get_many([event_id]):
            raise NotFoundError("Event not found.")
        wanted = " ".join(search.split())
        by_name = sum(char.isalpha() for char in wanted) >= MIN_LETTERS
        if not by_name and not any(char.isdigit() for char in wanted):
            raise ValidationError(f"Type at least {MIN_LETTERS} letters of the name, or the whole code.")
        found = Gateways.students.search(wanted, by_name=by_name, limit=MAX_FOUND, not_of=user.pk)
        caller.disclose(STUDENT, [one.beneficiary_id for one in found])
        record_audit_event(
            action="finance.student.search",
            resource_type="event",
            resource_id=str(event_id),
            outcome="success",
            actor_id=user.pk,
            actor_role=acting_role(decision),
            policy_id=decision.policy_id,
            metadata={"found": len(found), "beneficiary_ids": [str(one.beneficiary_id) for one in found]},
        )
        return found

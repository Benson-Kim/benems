"""Whether a stored response may be sent again."""

from __future__ import annotations

import uuid
from datetime import datetime

from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.platform.domain.errors import NotFoundError
from apps.platform.services.audit import record_audit_event
from apps.platform.services.sensitive_reads import guard_sensitive_read
from apps.scholarships.services.context import APPLICATION, CYCLE, own_applications, staff_applications, writing


def confirm_replay(
    user: AppUser, application_id: uuid.UUID, *, as_graduate: bool = False, is_own_recusal: bool = False, now: datetime
) -> None:
    """Refuse a replay about a case that has closed to the caller since, and record the ones that are sent.

    ``is_own_recusal`` marks the receipt of declaring one's own conflict. It holds ids only, and declaring the
    conflict is what closed the case, so its retry still succeeds for someone who still works on scholarships."""
    with writing(user, now) as caller:
        if is_own_recusal:
            caller.authorize(Action.SCHOLARSHIP_VIEW)
        else:
            applications = own_applications(caller) if as_graduate else staff_applications(caller)
            if not applications.filter(pk=application_id).exists():
                raise NotFoundError("Application not found.")
            guard_sensitive_read(actor_id=user.pk, resource_type=APPLICATION, record_ids=[application_id], now=now)
        record_audit_event(
            action="scholarship.replay",
            resource_type=APPLICATION,
            resource_id=str(application_id),
            outcome="success",
            actor_id=user.pk,
            metadata={"as_graduate": as_graduate},
        )


def confirm_cycle_replay(user: AppUser, cycle_id: uuid.UUID, *, now: datetime) -> None:
    """Refuse a replay to someone who no longer manages cycles, and record the ones that are sent."""
    with writing(user, now) as caller:
        caller.authorize(Action.SCHOLARSHIP_MANAGE)
        record_audit_event(
            action="scholarship.replay",
            resource_type=CYCLE,
            resource_id=str(cycle_id),
            outcome="success",
            actor_id=user.pk,
        )

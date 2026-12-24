"""Whether a stored response may be sent again."""

from __future__ import annotations

import uuid
from datetime import datetime

from apps.identity.models import AppUser
from apps.platform.domain.errors import NotFoundError
from apps.platform.services.audit import record_audit_event
from apps.platform.services.sensitive_reads import guard_sensitive_read
from apps.scholarships.services.context import APPLICATION, own_applications, staff_applications, writing


def confirm_replay(
    user: AppUser, application_id: uuid.UUID, *, as_graduate: bool = False, is_own_recusal: bool = False, now: datetime
) -> None:
    """Refuse a replay about a case that has closed to the caller since, and record the ones that are sent.

    ``is_own_recusal`` marks the receipt of declaring one's own conflict. It holds ids only, and declaring the
    conflict is what closed the case, so its retry still succeeds."""
    with writing(user, now) as caller:
        if not is_own_recusal:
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

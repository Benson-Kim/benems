from __future__ import annotations

import uuid
from datetime import datetime

from apps.identity.domain.policy import AuthorizationContext
from apps.identity.models import AppUser
from apps.platform.services.personal_data import registry


def context_about(actor: AppUser, subject_kind: str, subject_id: uuid.UUID, now: datetime) -> AuthorizationContext:
    """Nobody decides what happens to their own data, whichever of their records is named."""
    own = subject_id in registry.ids_of_account(subject_kind, actor.pk)
    return AuthorizationContext(now=now, disallow_actor_ids=frozenset({str(actor.pk)}) if own else frozenset())

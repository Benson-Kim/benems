from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime

from apps.platform.domain.errors import DomainError


class AccessBudgetExceededError(DomainError):
    """The person must pass a new identity check before reading more sensitive records."""

    status_code = 428
    code = "access_budget_exceeded"
    default_message = "You have opened many sensitive records. Confirm your identity to continue."

    def __init__(
        self, *, actor_id: uuid.UUID, windows: Sequence[str], limit: int, exceeded_at: datetime | None
    ) -> None:
        # The longest window passed is the one worth telling the person about.
        super().__init__(details={"window": windows[-1], "limit": limit})
        self.actor_id = actor_id
        self.windows = tuple(windows)
        self.limit = limit
        # None when the person was already waiting for a check, so nothing new needs recording.
        self.exceeded_at = exceeded_at

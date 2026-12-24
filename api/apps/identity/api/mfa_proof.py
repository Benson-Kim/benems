"""Proof, kept in the browser session, that its holder just passed an MFA check."""

from __future__ import annotations

from collections.abc import Collection
from datetime import UTC, datetime, timedelta

from allauth.account.authentication import get_authentication_records
from django.http import HttpRequest

from apps.identity.models import AppUser
from apps.identity.services.sessions import STEP_UP_MAX_AGE_SECONDS

STEP_UP_WINDOW = timedelta(seconds=STEP_UP_MAX_AGE_SECONDS)


def latest_mfa_proof(request: HttpRequest, user: AppUser, types: Collection[str], now: datetime) -> datetime | None:
    """When this session last confirmed itself with an authenticator of one of ``types``, if that was within
    the step-up window. Signing in does not count, only a confirmation made on purpose afterwards."""
    stamps = [
        float(record["at"])
        for record in get_authentication_records(request, user)
        if record.get("method") == "mfa"
        and record.get("reauthenticated") is True
        and record.get("type") in types
        and isinstance(record.get("at"), int | float)
    ]
    if not stamps:
        return None
    proven_at = datetime.fromtimestamp(max(stamps), tz=UTC)
    return proven_at if timedelta(0) <= now - proven_at <= STEP_UP_WINDOW else None

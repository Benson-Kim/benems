from __future__ import annotations

from typing import Any

from django.conf import settings
from django.core.checks import CheckMessage, Error, register

from apps.detection.domain.limits import DEFAULT_ROLE
from apps.identity.domain.roles import Role
from apps.platform.services.paging import MAX_PAGE_SIZE


@register()
def check_read_limits(app_configs: object, **kwargs: Any) -> list[CheckMessage]:
    """A limit below one full page could never be satisfied, even straight after an identity check."""
    limits = settings.SENSITIVE_READ_LIMITS
    problems: list[CheckMessage] = []
    if DEFAULT_ROLE not in limits:
        problems.append(Error("SENSITIVE_READ_LIMITS needs a default entry.", id="detection.E001"))
    for name in sorted(set(limits) - {DEFAULT_ROLE} - {role.value for role in Role}):
        problems.append(Error(f"SENSITIVE_READ_LIMITS names an unknown role {name!r}.", id="detection.E002"))
    for name, entry in limits.items():
        if not MAX_PAGE_SIZE <= entry["hour"] <= entry["day"]:
            problems.append(
                Error(f"SENSITIVE_READ_LIMITS for {name!r} needs {MAX_PAGE_SIZE} <= hour <= day.", id="detection.E003")
            )
    return problems

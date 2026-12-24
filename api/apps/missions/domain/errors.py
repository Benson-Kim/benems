from __future__ import annotations

from apps.platform.domain.errors import ConflictError


class ResourceConflictError(ConflictError):
    """The facilitator is taken at that time. Says nothing about the other booking: it may belong to an
    event the caller cannot see."""

    code = "RESOURCE_CONFLICT"
    default_message = "The facilitator is not available at that time."

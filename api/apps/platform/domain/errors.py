"""Typed domain errors. The HTTP layer maps each one to its status code and a stable error code."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, ClassVar


class DomainError(Exception):
    status_code: ClassVar[int] = 400
    code: ClassVar[str] = "domain_error"
    default_message: ClassVar[str] = "The request could not be completed."

    def __init__(self, message: str | None = None, *, details: Mapping[str, Any] | None = None) -> None:
        self.message = message or self.default_message
        self.details: dict[str, Any] = dict(details or {})
        super().__init__(self.message)


class ValidationError(DomainError):
    status_code = 400
    code = "validation_failed"
    default_message = "The request is not valid."


class CompartmentRequiredError(DomainError):
    status_code = 400
    code = "active_compartment_required"
    default_message = "Choose which of your access grants to work under, then try again."


class AuthRequiredError(DomainError):
    status_code = 401
    code = "authentication_required"
    default_message = "Sign in to continue."


class PermissionDeniedError(DomainError):
    status_code = 403
    code = "permission_denied"
    default_message = "You do not have permission to do this."


class StepUpRequiredError(DomainError):
    status_code = 403
    code = "step_up_required"
    default_message = "Confirm your identity again to continue."


class CompartmentInactiveError(DomainError):
    status_code = 403
    code = "compartment_grant_inactive"
    default_message = "The access you chose is no longer active. Choose another, or ask for access."


class NotFoundError(DomainError):
    status_code = 404
    code = "not_found"
    default_message = "The requested item was not found."


class ConflictError(DomainError):
    status_code = 409
    code = "conflict"
    default_message = "The request conflicts with the current state."


class IdempotencyConflictError(ConflictError):
    code = "idempotency_conflict"
    default_message = (
        "This was already sent once, with other details or under other access. "
        "Reload the page and check whether it went through before you try again."
    )


class PreconditionFailedError(DomainError):
    status_code = 412
    code = "precondition_failed"
    default_message = "The item changed since you loaded it."


class PreconditionRequiredError(DomainError):
    status_code = 428
    code = "precondition_required"
    default_message = "Send If-Match with the ETag of the version you are changing."


class RateLimitError(DomainError):
    status_code = 429
    code = "rate_limited"
    default_message = "Too many requests. Try again later."

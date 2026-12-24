"""Refusals with their own code, so a client can explain each one without reading its message."""

from __future__ import annotations

from apps.platform.domain.errors import ConflictError


class InvalidTransitionError(ConflictError):
    code = "invalid_state_transition"
    default_message = "That step is not possible from the current state."


class CycleClosedError(ConflictError):
    code = "cycle_closed"
    default_message = "This scholarship cycle is not taking applications."


class DuplicateApplicationError(ConflictError):
    code = "duplicate_application"
    default_message = "This graduate already has an application in this cycle."


class DuplicateCycleError(ConflictError):
    code = "duplicate_cycle"
    default_message = "A scholarship cycle with this name already exists."


class DuplicateAwardError(ConflictError):
    code = "duplicate_award"
    default_message = "This application already has an award."


class PolicyRatificationRequiredError(ConflictError):
    code = "policy_ratification_required"
    default_message = "Decisions stay closed until the scholarship policy is ratified."


class StaleCaseError(ConflictError):
    code = "stale_version"
    default_message = "The application changed since you loaded it."


class ReviewLockedError(ConflictError):
    code = "review_locked"
    default_message = "You have already recommended on this revision."


class LimitReachedError(ConflictError):
    code = "limit_reached"
    default_message = "This application has reached its limit."

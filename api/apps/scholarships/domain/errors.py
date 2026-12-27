"""Refusals with their own code, so a client can explain each one without reading its message."""

from __future__ import annotations

from apps.platform.domain.errors import ConflictError, PermissionDeniedError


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
    default_message = "You have already recommended on this application as it stands."


class LimitReachedError(ConflictError):
    code = "limit_reached"
    default_message = "This application has reached its limit."


class DuplicateDraftError(ConflictError):
    code = "duplicate_rubric_draft"
    default_message = "This cycle already has a draft of its rules."


class RubricSettledError(ConflictError):
    code = "rubric_settled"
    default_message = "These rules are settled. Propose an amendment to change them."


class SecondPersonRequiredError(PermissionDeniedError):
    code = "second_person_required"
    default_message = "Someone who did not write these rules must take this step."


class CycleConflictError(PermissionDeniedError):
    code = "cycle_conflict_of_interest"
    default_message = "You have a conflict of interest with an application in this cycle."


class DuplicateContestError(ConflictError):
    code = "duplicate_contest"
    default_message = "You have already asked for this result to be looked at again."

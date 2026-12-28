from __future__ import annotations

from apps.platform.domain.errors import ConflictError, DomainError


class CallsUnavailableError(DomainError):
    status_code = 503
    code = "calls_unavailable"
    default_message = "Calls cannot be reached right now. Try again in a moment."


class CallEndedError(ConflictError):
    code = "call_ended"
    default_message = "This call has ended."


class NotAdmittedError(ConflictError):
    code = "not_admitted"
    default_message = "Wait until someone lets you in."


class KeysBehindError(ConflictError):
    code = "call_rekey_required"
    default_message = "Someone was removed from this call. It continues once its keys have changed."


class CallLockedError(ConflictError):
    code = "call_locked"
    default_message = "This call is locked. Ask its host to let you in."

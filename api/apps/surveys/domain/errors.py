from __future__ import annotations

from apps.platform.domain.errors import DomainError


class InvalidLogicError(DomainError):
    """The survey is well formed, but its conditions cannot work as written."""

    status_code = 422
    code = "logic_invalid"
    default_message = "The survey's conditions do not work as written."


class LogicTooComplexError(DomainError):
    status_code = 422
    code = "logic_too_complex"
    default_message = "The conditions are too complex to check. Use fewer questions or choices in them."


class ResultsWithheldError(DomainError):
    status_code = 409
    code = "results_withheld"
    default_message = "Results are not available yet."

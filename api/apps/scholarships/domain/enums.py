"""Every state and choice of the scholarship process, stored and sent by these exact values."""

from __future__ import annotations

from enum import StrEnum


class CycleState(StrEnum):
    DRAFT = "DRAFT"
    OPEN = "OPEN"
    CLOSED = "CLOSED"


class CycleCommand(StrEnum):
    OPEN = "OPEN"
    CLOSE = "CLOSE"


class ApplicationState(StrEnum):
    DRAFT = "DRAFT"
    SUBMITTED = "SUBMITTED"
    UNDER_REVIEW = "UNDER_REVIEW"
    NEEDS_INFORMATION = "NEEDS_INFORMATION"
    DECISION_READY = "DECISION_READY"
    APPROVED = "APPROVED"
    DECLINED = "DECLINED"
    WITHDRAWN = "WITHDRAWN"


class ApplicationCommand(StrEnum):
    SUBMIT = "SUBMIT"
    REQUEST_INFORMATION = "REQUEST_INFORMATION"
    RECORD_INFORMATION = "RECORD_INFORMATION"
    WITHDRAW = "WITHDRAW"


class ApplicationSource(StrEnum):
    PORTAL = "PORTAL"
    STAFF_ENTRY = "STAFF_ENTRY"
    HISTORICAL_IMPORT = "HISTORICAL_IMPORT"


class RevisionKind(StrEnum):
    INITIAL = "INITIAL"
    AMENDMENT = "AMENDMENT"
    INFORMATION_REQUESTED = "INFORMATION_REQUESTED"
    INFORMATION_RECORDED = "INFORMATION_RECORDED"
    RECONSIDERATION = "RECONSIDERATION"


class ChecklistStatus(StrEnum):
    PENDING = "PENDING"
    RECEIVED = "RECEIVED"
    VERIFIED = "VERIFIED"
    WAIVED = "WAIVED"


class AssignmentState(StrEnum):
    ASSIGNED = "ASSIGNED"
    CONFLICT_DECLARED = "CONFLICT_DECLARED"
    REMOVED = "REMOVED"


class AssignmentCommand(StrEnum):
    ASSIGN = "ASSIGN"
    REMOVE = "REMOVE"


class Recommendation(StrEnum):
    AWARD = "AWARD"
    DECLINE = "DECLINE"


class DecisionOutcome(StrEnum):
    APPROVED = "APPROVED"
    DECLINED = "DECLINED"


class DecisionSource(StrEnum):
    PORTAL = "PORTAL"
    HISTORICAL_IMPORT = "HISTORICAL_IMPORT"


class DatePrecision(StrEnum):
    EXACT_TIMESTAMP = "EXACT_TIMESTAMP"
    DATE = "DATE"
    UNKNOWN = "UNKNOWN"


class AwardState(StrEnum):
    PENDING_ACTIVATION = "PENDING_ACTIVATION"
    ACTIVE = "ACTIVE"
    ON_HOLD = "ON_HOLD"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"


class HoldKind(StrEnum):
    NONE = ""
    MANUAL = "MANUAL"
    RECONSIDERATION = "RECONSIDERATION"


class AwardCommand(StrEnum):
    ACTIVATE = "ACTIVATE"
    HOLD = "HOLD"
    RESUME = "RESUME"
    COMPLETE = "COMPLETE"
    CANCEL = "CANCEL"


class AwardAction(StrEnum):
    """What an award history entry records."""

    CREATE = "CREATE"
    ACTIVATE = "ACTIVATE"
    HOLD = "HOLD"
    RECONSIDERATION_HOLD = "RECONSIDERATION_HOLD"
    RESUME = "RESUME"
    COMPLETE = "COMPLETE"
    CANCEL = "CANCEL"


class ReconsiderationAwardAction(StrEnum):
    """What reopening a decision does to a live award."""

    HOLD = "HOLD"
    CANCEL = "CANCEL"


class ScoreVisibility(StrEnum):
    """Who may read the scores of a cycle. Settles when it opens."""

    BLIND_UNTIL_RECOMMENDATION_SUBMITTED = "blind_until_recommendation_submitted"
    COORDINATOR_TRIAGE_ONLY = "coordinator_triage_only"
    VISIBLE_TO_ASSIGNED_REVIEWERS = "visible_to_assigned_reviewers"


class RubricStatus(StrEnum):
    DRAFT = "draft"
    FROZEN = "frozen"
    SUPERSEDED = "superseded"


class AmendmentState(StrEnum):
    PROPOSED = "proposed"
    APPROVED = "approved"


class OpenQuestion(StrEnum):
    """Whether something an applicant asked keeps a case from being decided. Said without what it was about, which
    would tell the result to someone who may not know it yet."""

    NONE = "none"
    WAITING = "waiting"
    NOBODY_CAN_SETTLE = "nobody_can_settle"


class ContestState(StrEnum):
    OPEN = "open"
    UPHELD = "upheld"
    # A person had the facts looked up again and the rules applied to them once more.
    REASSESSED = "reassessed"

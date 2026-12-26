"""Refusals specific to the programme. Each carries the HTTP status of its base class."""

from __future__ import annotations

from collections.abc import Iterable

from apps.missions.domain.enums import Gate
from apps.platform.domain.errors import ConflictError


class ResourceConflictError(ConflictError):
    """Says nothing of what the volunteer is already booked for: the caller may not be allowed to know."""

    code = "resource_conflict"
    default_message = "This volunteer is not free at that time."


class PhaseChangeError(ConflictError):
    code = "event_phase_change"
    default_message = "The event cannot take that step from the phase it is in."


class NotReadyError(ConflictError):
    code = "event_not_ready"
    default_message = "The plan is not ready for this step yet."

    def __init__(self, unmet: Iterable[Gate]) -> None:
        super().__init__(details={"unmet": [gate.value for gate in unmet]})


class ProgrammeClosedError(ConflictError):
    code = "programme_closed"
    default_message = "A completed or cancelled event cannot be changed."


class ProgrammeFixedError(ConflictError):
    code = "programme_fixed"
    default_message = "Dates can only move before the event starts."


class RetreatExistsError(ConflictError):
    code = "retreat_exists"
    default_message = "This mission trip already has a retreat."


class CycleTakenError(ConflictError):
    code = "mission_cycle_taken"
    default_message = "Another mission trip already covers that year or uses that code."


class AlreadyThereError(ConflictError):
    code = "already_there"
    default_message = "That is already on the list."


class GraduateLinkMissingError(ConflictError):
    code = "graduate_link_missing"
    default_message = "A graduate leader must be linked to their graduate record first."


class AttendanceRolledUpError(ConflictError):
    code = "attendance_rolled_up"
    default_message = "Attendance at a retreat comes from its days. Record it on the day instead."


class ApprovalMissingError(ConflictError):
    code = "approval_missing"
    default_message = "There is no current approval to withdraw."


class PackUnavailableError(ConflictError):
    code = "operations_pack_unavailable"
    default_message = "This operations pack has expired or was withdrawn. Prepare a new one."

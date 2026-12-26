"""The kinds of committee, the offices people hold on them and the roles each office takes."""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum


class GovernanceKind(StrEnum):
    BOARD = "board"
    STANDING_COMMITTEE = "standing_committee"
    WORKING_GROUP = "working_group"


class Office(StrEnum):
    CHAIR = "chair"
    SECRETARY = "secretary"
    TREASURER = "treasurer"
    REVIEWER = "reviewer"
    APPROVER = "approver"
    MEMBER = "member"
    OBSERVER = "observer"


COMMITTEE_MEMBER = "Committee member"
COMMITTEE_OBSERVER = "Committee observer"
FINANCE_OFFICER = "Finance officer"
FINANCE_APPROVER = "Finance approver"
EXTERNAL_GUEST = "External guest"

# The first role is the one an appointment gives when it names none.
OFFICE_ALLOWED_ROLES: Mapping[Office, tuple[str, ...]] = {
    Office.CHAIR: (COMMITTEE_MEMBER,),
    Office.SECRETARY: (COMMITTEE_MEMBER,),
    Office.TREASURER: (FINANCE_OFFICER, COMMITTEE_MEMBER),
    Office.REVIEWER: (COMMITTEE_MEMBER,),
    Office.APPROVER: (FINANCE_APPROVER, COMMITTEE_MEMBER),
    Office.MEMBER: (COMMITTEE_MEMBER,),
    Office.OBSERVER: (COMMITTEE_OBSERVER,),
}
# Who may give access to the committee's work on its behalf.
SHARING_OFFICES = frozenset({Office.CHAIR, Office.SECRETARY})
MIN_QUORUM = 2


def may_vote(office: Office) -> bool:
    return office is not Office.OBSERVER


def role_for(office: Office, asked: str | None) -> str | None:
    """The role an appointment gives, or None when ``asked`` does not fit the office."""
    allowed = OFFICE_ALLOWED_ROLES[office]
    if asked is None:
        return allowed[0]
    return asked if asked in allowed else None

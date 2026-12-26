"""What erasing a person does to committee records. Offices, votes and decisions stay, since they are the
organization's own record; the words written about someone go."""

from __future__ import annotations

from apps.identity.personal_data import USER
from apps.platform.records import NEXT_REVISION
from apps.platform.services.personal_data import (
    ANY_KIND,
    ERASED_TEXT,
    PersonalData,
    erased_if_set,
    mentioning,
    registry,
)
from apps.workspaces.models import (
    CommitteeConflictRecusal,
    CommitteeMembership,
    CommitteeMotion,
    CrossCommitteeCollaborationLink,
    SchoolActivityWindow,
)

_NAMES_A_COMMITTEE = "Names a committee, never a person"
_FIXED_KIND = "The same word on every row"

registry.declare(
    PersonalData(
        "workspaces.CommitteeWorkspace",
        keep={
            "scope_kind": _FIXED_KIND,
            "code": _NAMES_A_COMMITTEE,
            "slug": _NAMES_A_COMMITTEE,
            "name": _NAMES_A_COMMITTEE,
            "charter_summary": "Says what the committee is for",
            "mandate_valid_until": "Says when the committee ends",
            "archive_reason": "Says why the committee closed",
        },
    ),
    PersonalData(
        "workspaces.CommitteeMembership",
        rows={USER: lambda subject: CommitteeMembership.objects.filter(user_id=subject.subject_id)},
        erase={
            "appointment_note": erased_if_set("appointment_note"),
            "removal_note": erased_if_set("removal_note"),
        },
        keep={"scope_kind": _FIXED_KIND},
    ),
    PersonalData("workspaces.WorkspaceResourcePin"),
    PersonalData(
        "workspaces.CrossCommitteeCollaborationLink",
        rows={ANY_KIND: mentioning(CrossCommitteeCollaborationLink, "purpose", "revocation_reason")},
        erase={
            "purpose": ERASED_TEXT,
            "revocation_reason": erased_if_set("revocation_reason"),
            **NEXT_REVISION,
        },
    ),
    PersonalData(
        "workspaces.CommitteeMotion",
        rows={ANY_KIND: mentioning(CommitteeMotion, "title", "body")},
        erase={"title": ERASED_TEXT, "body": erased_if_set("body"), **NEXT_REVISION},
    ),
    PersonalData("workspaces.CommitteeVote"),
    PersonalData(
        "workspaces.CommitteeConflictRecusal",
        rows={USER: lambda subject: CommitteeConflictRecusal.objects.filter(user_id=subject.subject_id)},
        erase={"reason": ERASED_TEXT},
    ),
    PersonalData(
        "workspaces.SchoolActivityWindow",
        rows={ANY_KIND: mentioning(SchoolActivityWindow, "title", "note")},
        erase={"title": ERASED_TEXT, "note": erased_if_set("note"), **NEXT_REVISION},
    ),
    PersonalData(
        "workspaces.BeneficiaryContactLoad",
        keep={"contact_on": "A day says nothing about anyone once the record it points at is erased"},
    ),
)

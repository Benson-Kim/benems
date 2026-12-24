"""Family members and guardians, and notes about the household.

Every write holds the beneficiary's lock, so none can slip in while the record is being merged or moved.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime
from typing import TypedDict

from django.utils import timezone

from apps.beneficiaries.domain.values import NOTE_READERS, NoteAudience
from apps.beneficiaries.models import Beneficiary, FamilyMember, FamilyNote
from apps.beneficiaries.services.about import (
    not_future,
    readable_by,
    record_child_change,
    require_author_or_steward,
    trimmed,
)
from apps.beneficiaries.services.access import lock_beneficiary, read_subject
from apps.beneficiaries.services.people import attach_accounts
from apps.identity.domain.policy import Action, PolicyDecision
from apps.identity.models import AppUser
from apps.platform.domain.errors import ConflictError, NotFoundError
from apps.platform.records import VersionGuard
from apps.platform.services.paging import CursorPage, Keyset, cursor_page
from apps.platform.services.sensitive_reads import guard_sensitive_read
from apps.schools.services.access import acting_as

_MEMBER_ORDER = Keyset("family-members", ("-created_at", "-id"))
_NOTE_ORDER = Keyset("family-notes", ("-created_at", "-id"))


class MemberDetails(TypedDict, total=False):
    """full_name and relationship are required to add a member; a change sends only what it changes."""

    full_name: str
    relationship: str
    is_guardian: bool
    phone: str
    email: str
    occupation: str
    date_of_birth: date | None
    gender: str
    marital_status: str
    employment_status: str
    education_level: str
    monthly_income: str
    id_number: str
    notes: str


@dataclass(frozen=True, slots=True)
class NoteDetails:
    body: str
    audience: NoteAudience
    category: str = ""
    noted_on: date | None = None
    member_id: uuid.UUID | None = None


def list_family_members(
    actor: AppUser,
    beneficiary_id: uuid.UUID,
    *,
    archived: bool = False,
    cursor: str | None = None,
    limit: int = 50,
    now: datetime | None = None,
) -> CursorPage[FamilyMember]:
    with acting_as(actor):
        beneficiary = read_subject(actor, Action.BENEFICIARY_VIEW_FAMILY, beneficiary_id, now or timezone.now())
        rows = beneficiary.family_members.filter(archived_at__isnull=not archived)
        return cursor_page(rows, _MEMBER_ORDER, cursor=cursor, limit=limit)


def get_family_member(
    actor: AppUser, beneficiary_id: uuid.UUID, member_id: uuid.UUID, *, now: datetime | None = None
) -> FamilyMember:
    with acting_as(actor):
        return _member(
            read_subject(actor, Action.BENEFICIARY_VIEW_FAMILY, beneficiary_id, now or timezone.now()), member_id
        )


def add_family_member(
    actor: AppUser, beneficiary_id: uuid.UUID, details: MemberDetails, *, now: datetime | None = None
) -> FamilyMember:
    now = now or timezone.now()
    with acting_as(actor):
        beneficiary, decision = lock_beneficiary(actor, Action.BENEFICIARY_EDIT, beneficiary_id, now)
        beneficiary.require_active()
        member = FamilyMember.objects.create(
            beneficiary=beneficiary, created_by=actor, created_at=now, updated_at=now, **trimmed(details)
        )
        record_child_change("beneficiary.family_member.create", "family_member", member, beneficiary, actor, decision)
    return member


def _member(beneficiary: Beneficiary, member_id: uuid.UUID) -> FamilyMember:
    member = beneficiary.family_members.filter(pk=member_id).first()
    if member is None:
        raise NotFoundError("Family member not found.")
    return member


def _change_member(
    actor: AppUser, beneficiary_id: uuid.UUID, member_id: uuid.UUID, expected: VersionGuard, now: datetime
) -> tuple[FamilyMember, Beneficiary, PolicyDecision]:
    beneficiary, decision = lock_beneficiary(actor, Action.BENEFICIARY_EDIT, beneficiary_id, now)
    beneficiary.require_active()
    member = _member(beneficiary, member_id)
    expected.check(member.version)
    return member, beneficiary, decision


def update_family_member(
    actor: AppUser,
    beneficiary_id: uuid.UUID,
    member_id: uuid.UUID,
    expected: VersionGuard,
    changes: MemberDetails,
    *,
    now: datetime | None = None,
) -> FamilyMember:
    now = now or timezone.now()
    with acting_as(actor):
        member, beneficiary, decision = _change_member(actor, beneficiary_id, member_id, expected, now)
        member.require_active()
        changed = member.apply(trimmed(changes))
        if changed:
            member.save_revision(changed, now)
            record_child_change(
                "beneficiary.family_member.update",
                "family_member",
                member,
                beneficiary,
                actor,
                decision,
                fields=list(changed),
            )
        else:
            guard_sensitive_read(actor_id=actor.pk, resource_type="family_member", record_ids=[member.pk])
    return member


def archive_family_member(
    actor: AppUser,
    beneficiary_id: uuid.UUID,
    member_id: uuid.UUID,
    expected: VersionGuard,
    reason: str,
    *,
    now: datetime | None = None,
) -> FamilyMember:
    now = now or timezone.now()
    with acting_as(actor):
        member, beneficiary, decision = _change_member(actor, beneficiary_id, member_id, expected, now)
        member.archive(actor, reason, now)
        record_child_change("beneficiary.family_member.archive", "family_member", member, beneficiary, actor, decision)
    return member


def restore_family_member(
    actor: AppUser,
    beneficiary_id: uuid.UUID,
    member_id: uuid.UUID,
    expected: VersionGuard,
    *,
    now: datetime | None = None,
) -> FamilyMember:
    now = now or timezone.now()
    with acting_as(actor):
        member, beneficiary, decision = _change_member(actor, beneficiary_id, member_id, expected, now)
        member.restore(now)
        record_child_change("beneficiary.family_member.restore", "family_member", member, beneficiary, actor, decision)
    return member


def make_primary_contact(
    actor: AppUser,
    beneficiary_id: uuid.UUID,
    member_id: uuid.UUID,
    expected: VersionGuard,
    *,
    now: datetime | None = None,
) -> FamilyMember:
    """Make this member the one staff contact first; whoever held that before gives it up."""
    now = now or timezone.now()
    with acting_as(actor):
        member, beneficiary, decision = _change_member(actor, beneficiary_id, member_id, expected, now)
        member.require_active()
        if member.is_primary_contact:
            raise ConflictError("This person is already the primary contact.")
        previous = beneficiary.family_members.filter(is_primary_contact=True).first()
        if previous is not None:
            previous.is_primary_contact = False
            previous.save_revision(("is_primary_contact",), now)
        member.is_primary_contact = True
        member.save_revision(("is_primary_contact",), now)
        record_child_change("beneficiary.family_member.primary", "family_member", member, beneficiary, actor, decision)
    return member


def list_family_notes(
    actor: AppUser,
    beneficiary_id: uuid.UUID,
    *,
    cursor: str | None = None,
    limit: int = 50,
    now: datetime | None = None,
) -> CursorPage[FamilyNote]:
    now = now or timezone.now()
    with acting_as(actor):
        beneficiary = read_subject(actor, Action.BENEFICIARY_VIEW, beneficiary_id, now)
        rows = beneficiary.family_notes.filter(
            readable_by(actor, beneficiary, NOTE_READERS, now), archived_at__isnull=True
        )
        page = cursor_page(rows, _NOTE_ORDER, cursor=cursor, limit=limit)
        attach_accounts(page.items, "author")
        return page


def _readable_note(actor: AppUser, beneficiary: Beneficiary, note_id: uuid.UUID, now: datetime) -> FamilyNote:
    note = beneficiary.family_notes.filter(readable_by(actor, beneficiary, NOTE_READERS, now), pk=note_id).first()
    if note is None:
        raise NotFoundError("Note not found.")
    attach_accounts([note], "author")
    return note


def get_family_note(
    actor: AppUser, beneficiary_id: uuid.UUID, note_id: uuid.UUID, *, now: datetime | None = None
) -> FamilyNote:
    now = now or timezone.now()
    with acting_as(actor):
        beneficiary = read_subject(actor, Action.BENEFICIARY_VIEW, beneficiary_id, now)
        return _readable_note(actor, beneficiary, note_id, now)


def add_family_note(
    actor: AppUser, beneficiary_id: uuid.UUID, details: NoteDetails, *, now: datetime | None = None
) -> FamilyNote:
    now = now or timezone.now()
    noted_on = not_future(details.noted_on, now, "note")
    with acting_as(actor):
        beneficiary, decision = lock_beneficiary(actor, Action.BENEFICIARY_NOTE, beneficiary_id, now)
        beneficiary.require_active()
        member = _member(beneficiary, details.member_id) if details.member_id else None
        note = FamilyNote.objects.create(
            beneficiary=beneficiary,
            member=member,
            category=details.category.strip(),
            body=details.body.strip(),
            audience=details.audience.value,
            noted_on=noted_on,
            author=actor,
            created_at=now,
            updated_at=now,
        )
        record_child_change("beneficiary.family_note.create", "family_note", note, beneficiary, actor, decision)
    return note


def archive_family_note(
    actor: AppUser,
    beneficiary_id: uuid.UUID,
    note_id: uuid.UUID,
    expected: VersionGuard,
    reason: str,
    *,
    now: datetime | None = None,
) -> FamilyNote:
    now = now or timezone.now()
    with acting_as(actor):
        beneficiary, decision = lock_beneficiary(actor, Action.BENEFICIARY_NOTE, beneficiary_id, now)
        beneficiary.require_active()
        note = _readable_note(actor, beneficiary, note_id, now)
        require_author_or_steward(actor, note, beneficiary, now)
        expected.check(note.version)
        note.archive(actor, reason, now)
        record_child_change("beneficiary.family_note.archive", "family_note", note, beneficiary, actor, decision)
    return note

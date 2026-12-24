from __future__ import annotations

import uuid
from typing import cast

from django.http import HttpRequest, JsonResponse

from apps.beneficiaries.api import schemas as s
from apps.beneficiaries.domain.values import NoteAudience
from apps.beneficiaries.models import FamilyMember, FamilyNote
from apps.beneficiaries.services import household
from apps.identity.api.decorators import current_user
from apps.identity.api.endpoints import ArchiveRequest, disclose, reads, versioned_response, writes
from apps.identity.api.routing import EndpointSpec, parse_body, parse_query, respond
from apps.identity.api.schemas import CursorQuery, EmptyRequest
from apps.identity.domain.policy import Action
from apps.platform.http.etag import if_match

TAG = "family"


def _member(row: FamilyMember) -> s.FamilyMemberResponse:
    return s.FamilyMemberResponse(
        id=row.id,
        version=row.version,
        beneficiary_id=row.beneficiary_id,
        full_name=row.full_name,
        relationship=row.relationship,
        is_guardian=row.is_guardian,
        is_primary_contact=row.is_primary_contact,
        phone=row.phone,
        email=row.email,
        occupation=row.occupation,
        date_of_birth=row.date_of_birth,
        gender=row.gender,
        marital_status=row.marital_status,
        employment_status=row.employment_status,
        education_level=row.education_level,
        monthly_income=row.monthly_income,
        id_number=row.id_number,
        notes=row.notes,
        archived_at=row.archived_at,
        archive_reason=row.archive_reason,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _respond_member(row: FamilyMember, status: int = 200) -> JsonResponse:
    return versioned_response(_member(row), row.version, status)


def _read_member(request: HttpRequest, member_id: uuid.UUID, /, beneficiary_id: uuid.UUID, **_: object) -> JsonResponse:
    member = household.get_family_member(current_user(request), beneficiary_id, member_id)
    disclose(request, "family_member", [member.pk])
    return _respond_member(member)


@reads(
    Action.BENEFICIARY_VIEW_FAMILY,
    EndpointSpec(
        "listFamilyMembers",
        "A beneficiary's family members and guardians, newest first.",
        TAG,
        s.FamilyMemberPage,
        query=s.ArchivedQuery,
        errors=(404,),
    ),
)
def list_family(request: HttpRequest, beneficiary_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, s.ArchivedQuery)
    page = household.list_family_members(
        current_user(request), beneficiary_id, archived=query.archived, cursor=query.cursor, limit=query.limit
    )
    disclose(request, "family_member", [row.pk for row in page.items])
    return respond(s.FamilyMemberPage(items=[_member(row) for row in page.items], next_cursor=page.next_cursor))


@writes(
    Action.BENEFICIARY_EDIT,
    EndpointSpec(
        "addFamilyMember",
        "Add a family member or guardian.",
        TAG,
        s.FamilyMemberResponse,
        status=201,
        request=s.FamilyMemberCreate,
        errors=(404, 409),
    ),
    recall=_read_member,
)
def add_family_member(request: HttpRequest, beneficiary_id: uuid.UUID) -> JsonResponse:
    details = cast(household.MemberDetails, parse_body(request, s.FamilyMemberCreate).model_dump())
    member = household.add_family_member(current_user(request), beneficiary_id, details)
    return _respond_member(member, 201)


@writes(
    Action.BENEFICIARY_EDIT,
    EndpointSpec(
        "updateFamilyMember",
        "Change a family member's details.",
        TAG,
        s.FamilyMemberResponse,
        request=s.FamilyMemberUpdate,
        errors=(404, 409),
    ),
    recall=_read_member,
    versioned=True,
)
def update_family_member(request: HttpRequest, beneficiary_id: uuid.UUID, member_id: uuid.UUID) -> JsonResponse:
    changes = cast(household.MemberDetails, parse_body(request, s.FamilyMemberUpdate).sent())
    member = household.update_family_member(
        current_user(request), beneficiary_id, member_id, if_match(request), changes
    )
    return _respond_member(member)


@writes(
    Action.BENEFICIARY_EDIT,
    EndpointSpec(
        "archiveFamilyMember",
        "Archive a family member. They stop being the primary contact.",
        TAG,
        s.FamilyMemberResponse,
        request=ArchiveRequest,
        errors=(404, 409),
    ),
    recall=_read_member,
    versioned=True,
)
def archive_family_member(request: HttpRequest, beneficiary_id: uuid.UUID, member_id: uuid.UUID) -> JsonResponse:
    reason = parse_body(request, ArchiveRequest).reason
    member = household.archive_family_member(
        current_user(request), beneficiary_id, member_id, if_match(request), reason
    )
    return _respond_member(member)


@writes(
    Action.BENEFICIARY_EDIT,
    EndpointSpec(
        "restoreFamilyMember",
        "Restore an archived family member.",
        TAG,
        s.FamilyMemberResponse,
        request=EmptyRequest,
        errors=(404, 409),
    ),
    recall=_read_member,
    versioned=True,
)
def restore_family_member(request: HttpRequest, beneficiary_id: uuid.UUID, member_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    member = household.restore_family_member(current_user(request), beneficiary_id, member_id, if_match(request))
    return _respond_member(member)


@writes(
    Action.BENEFICIARY_EDIT,
    EndpointSpec(
        "makePrimaryContact",
        "Make this person the primary contact, in place of any other.",
        TAG,
        s.FamilyMemberResponse,
        request=EmptyRequest,
        errors=(404, 409),
    ),
    recall=_read_member,
    versioned=True,
)
def make_primary_contact(request: HttpRequest, beneficiary_id: uuid.UUID, member_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    member = household.make_primary_contact(current_user(request), beneficiary_id, member_id, if_match(request))
    return _respond_member(member)


def _note(row: FamilyNote) -> s.FamilyNoteResponse:
    return s.FamilyNoteResponse(
        id=row.id,
        version=row.version,
        beneficiary_id=row.beneficiary_id,
        member_id=row.member_id,
        body=row.body,
        audience=NoteAudience(row.audience),
        category=row.category,
        noted_on=row.noted_on,
        author_id=row.author_id,
        author_name=row.author.display_name,
        archived_at=row.archived_at,
        created_at=row.created_at,
    )


def _respond_note(row: FamilyNote, status: int = 200) -> JsonResponse:
    return versioned_response(_note(row), row.version, status)


def _read_note(request: HttpRequest, note_id: uuid.UUID, /, beneficiary_id: uuid.UUID, **_: object) -> JsonResponse:
    note = household.get_family_note(current_user(request), beneficiary_id, note_id)
    disclose(request, "family_note", [note.pk])
    return _respond_note(note)


@reads(
    Action.BENEFICIARY_VIEW,
    EndpointSpec(
        "listFamilyNotes",
        "Notes about a beneficiary's household that you may read, newest first.",
        TAG,
        s.FamilyNotePage,
        query=CursorQuery,
        errors=(404,),
    ),
)
def list_notes(request: HttpRequest, beneficiary_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = household.list_family_notes(current_user(request), beneficiary_id, cursor=query.cursor, limit=query.limit)
    disclose(request, "family_note", [row.pk for row in page.items])
    return respond(s.FamilyNotePage(items=[_note(row) for row in page.items], next_cursor=page.next_cursor))


@writes(
    Action.BENEFICIARY_NOTE,
    EndpointSpec(
        "addFamilyNote",
        "Add a note about the household or one family member.",
        TAG,
        s.FamilyNoteResponse,
        status=201,
        request=s.FamilyNoteCreate,
        errors=(404, 409),
    ),
    recall=_read_note,
)
def add_note(request: HttpRequest, beneficiary_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.FamilyNoteCreate)
    note = household.add_family_note(
        current_user(request),
        beneficiary_id,
        household.NoteDetails(
            body=body.body,
            audience=body.audience,
            category=body.category,
            noted_on=body.noted_on,
            member_id=body.member_id,
        ),
    )
    return _respond_note(note, 201)


@writes(
    Action.BENEFICIARY_NOTE,
    EndpointSpec(
        "archiveFamilyNote",
        "Archive a note with a reason. Only its author or a records steward may.",
        TAG,
        s.FamilyNoteResponse,
        request=ArchiveRequest,
        errors=(404, 409),
    ),
    recall=_read_note,
    versioned=True,
)
def archive_note(request: HttpRequest, beneficiary_id: uuid.UUID, note_id: uuid.UUID) -> JsonResponse:
    reason = parse_body(request, ArchiveRequest).reason
    note = household.archive_family_note(current_user(request), beneficiary_id, note_id, if_match(request), reason)
    return _respond_note(note)

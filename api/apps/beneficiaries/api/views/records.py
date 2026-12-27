from __future__ import annotations

import uuid
from typing import cast

from django.http import HttpRequest, JsonResponse

from apps.beneficiaries.api import schemas as s
from apps.beneficiaries.domain.values import BeneficiaryStage, BeneficiaryStatus
from apps.beneficiaries.models import Beneficiary, BeneficiaryStatusHistory
from apps.beneficiaries.services import records
from apps.identity.api.decorators import current_user
from apps.identity.api.endpoints import ArchiveRequest, disclose, reads, versioned_response, writes
from apps.identity.api.routing import EndpointSpec, parse_body, parse_query, respond
from apps.identity.api.schemas import CursorQuery, EmptyRequest
from apps.identity.domain.policy import Action
from apps.platform.http.etag import if_match

TAG = "beneficiaries"


def _beneficiary(row: Beneficiary) -> s.BeneficiaryResponse:
    return s.BeneficiaryResponse(
        id=row.id,
        version=row.version,
        kh_code=row.kh_code,
        full_name=row.full_name,
        stage=BeneficiaryStage(row.stage),
        status=BeneficiaryStatus(row.status),
        level=row.level,
        county=row.county,
        case_owner=row.case_owner,
        last_contact_on=row.last_contact_on,
        birth_details="verified" if row.dob_verified_at else "recorded" if row.birth_year else "missing",
        school_id=row.school_id,
        school_name=row.school.name,
        user_id=row.user_id,
        merged_into_id=row.merged_into_id,
        archived_at=row.archived_at,
        archive_reason=row.archive_reason,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _respond(row: Beneficiary, status: int = 200) -> JsonResponse:
    return versioned_response(_beneficiary(row), row.version, status)


def _read(request: HttpRequest, beneficiary_id: uuid.UUID, /, **_: object) -> JsonResponse:
    row = records.get_beneficiary(current_user(request), beneficiary_id)
    disclose(request, "beneficiary", [row.pk])
    return _respond(row)


@reads(
    Action.BENEFICIARY_VIEW,
    EndpointSpec(
        "listBeneficiaries",
        "Beneficiaries in your schools, newest first. search matches part of a name or code.",
        TAG,
        s.BeneficiaryPage,
        query=s.BeneficiaryQuery,
    ),
)
def list_beneficiaries(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, s.BeneficiaryQuery)
    page = records.list_beneficiaries(
        current_user(request),
        records.BeneficiaryFilters(
            search=query.search,
            school_id=query.school_id,
            status=query.status,
            stage=query.stage,
            archived=query.archived,
        ),
        cursor=query.cursor,
        limit=query.limit,
    )
    disclose(request, "beneficiary", [row.pk for row in page.items])
    return respond(s.BeneficiaryPage(items=[_beneficiary(row) for row in page.items], next_cursor=page.next_cursor))


@writes(
    Action.BENEFICIARY_EDIT,
    EndpointSpec(
        "createBeneficiary",
        "Add a beneficiary to a school.",
        TAG,
        s.BeneficiaryResponse,
        status=201,
        request=s.BeneficiaryCreate,
        errors=(404, 409),
    ),
    recall=_read,
)
def create_beneficiary(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.BeneficiaryCreate)
    details = records.BeneficiaryDetails(
        school_id=body.school_id,
        full_name=body.full_name,
        stage=body.stage,
        status=body.status,
        kh_code=body.kh_code,
        level=body.level,
        county=body.county,
        case_owner=body.case_owner,
        last_contact_on=body.last_contact_on,
        date_of_birth=body.date_of_birth,
        birth_year=body.birth_year,
    )
    return _respond(records.create_beneficiary(current_user(request), details), 201)


@reads(
    Action.BENEFICIARY_VIEW,
    EndpointSpec("getBeneficiary", "One beneficiary.", TAG, s.BeneficiaryResponse, errors=(404,)),
    etag=True,
)
def get_beneficiary(request: HttpRequest, beneficiary_id: uuid.UUID) -> JsonResponse:
    return _read(request, beneficiary_id)


@writes(
    Action.BENEFICIARY_EDIT,
    EndpointSpec(
        "updateBeneficiary",
        "Change a beneficiary's details. A new school_id moves them, which needs authority over both schools.",
        TAG,
        s.BeneficiaryResponse,
        request=s.BeneficiaryUpdate,
        errors=(404, 409),
    ),
    recall=_read,
    versioned=True,
)
def update_beneficiary(request: HttpRequest, beneficiary_id: uuid.UUID) -> JsonResponse:
    changes = cast(records.BeneficiaryChanges, parse_body(request, s.BeneficiaryUpdate).sent())
    row = records.update_beneficiary(current_user(request), beneficiary_id, if_match(request), changes)
    return _respond(row)


@writes(
    Action.BENEFICIARY_EDIT,
    EndpointSpec(
        "archiveBeneficiary",
        "Archive a beneficiary with a reason.",
        TAG,
        s.BeneficiaryResponse,
        request=ArchiveRequest,
        errors=(404, 409),
    ),
    recall=_read,
    versioned=True,
)
def archive_beneficiary(request: HttpRequest, beneficiary_id: uuid.UUID) -> JsonResponse:
    reason = parse_body(request, ArchiveRequest).reason
    row = records.archive_beneficiary(current_user(request), beneficiary_id, if_match(request), reason)
    return _respond(row)


@writes(
    Action.BENEFICIARY_EDIT,
    EndpointSpec(
        "restoreBeneficiary",
        "Restore an archived beneficiary. A record that was merged stays archived.",
        TAG,
        s.BeneficiaryResponse,
        request=EmptyRequest,
        errors=(404, 409),
    ),
    recall=_read,
    versioned=True,
)
def restore_beneficiary(request: HttpRequest, beneficiary_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    return _respond(records.restore_beneficiary(current_user(request), beneficiary_id, if_match(request)))


@writes(
    Action.BENEFICIARY_LINK_ACCOUNT,
    EndpointSpec(
        "linkBeneficiaryAccount",
        "Let an account use the graduate portal as this beneficiary.",
        TAG,
        s.BeneficiaryResponse,
        request=s.AccountLink,
        errors=(404, 409),
    ),
    recall=_read,
    versioned=True,
    step_up=True,
)
def link_account(request: HttpRequest, beneficiary_id: uuid.UUID) -> JsonResponse:
    user_id = parse_body(request, s.AccountLink).user_id
    return _respond(records.link_account(current_user(request), beneficiary_id, if_match(request), user_id))


@writes(
    Action.BENEFICIARY_LINK_ACCOUNT,
    EndpointSpec(
        "unlinkBeneficiaryAccount",
        "Unlink the account from this beneficiary and end the access it was given as this graduate.",
        TAG,
        s.BeneficiaryResponse,
        request=EmptyRequest,
        errors=(404, 409),
    ),
    recall=_read,
    versioned=True,
    step_up=True,
)
def unlink_account(request: HttpRequest, beneficiary_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    return _respond(records.unlink_account(current_user(request), beneficiary_id, if_match(request)))


@reads(
    Action.PORTAL_MESSAGE_MANAGE,
    EndpointSpec(
        "getOwnBeneficiary",
        "The signed-in graduate's own record.",
        TAG,
        s.OwnBeneficiaryResponse,
        errors=(404,),
    ),
)
def get_own_beneficiary(request: HttpRequest) -> JsonResponse:
    row = records.get_own_beneficiary(current_user(request))
    disclose(request, "beneficiary", [row.pk])
    return respond(
        s.OwnBeneficiaryResponse(
            id=row.id,
            kh_code=row.kh_code,
            full_name=row.full_name,
            stage=BeneficiaryStage(row.stage),
            level=row.level,
            county=row.county,
            school_name=row.school.name,
        )
    )


def _status_entry(row: BeneficiaryStatusHistory) -> s.StatusEntry:
    return s.StatusEntry(
        id=row.id,
        from_status=BeneficiaryStatus(row.from_status) if row.from_status else None,
        to_status=BeneficiaryStatus(row.to_status),
        effective_on=row.effective_on,
        note=row.note,
        changed_by_id=row.changed_by_id,
        changed_by_name=row.changed_by.display_name,
        created_at=row.created_at,
    )


@reads(
    Action.BENEFICIARY_VIEW,
    EndpointSpec(
        "listBeneficiaryStatusHistory",
        "Every status change, newest first, including those of merged duplicates.",
        TAG,
        s.StatusPage,
        query=CursorQuery,
        errors=(404,),
    ),
)
def list_status_history(request: HttpRequest, beneficiary_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = records.list_status_history(current_user(request), beneficiary_id, cursor=query.cursor, limit=query.limit)
    disclose(request, "beneficiary", [beneficiary_id])
    return respond(s.StatusPage(items=[_status_entry(row) for row in page.items], next_cursor=page.next_cursor))


@writes(
    Action.BENEFICIARY_EDIT,
    EndpointSpec(
        "changeBeneficiaryStatus",
        "Move a beneficiary to another status and record it in the history.",
        TAG,
        s.BeneficiaryResponse,
        request=s.StatusChange,
        errors=(404, 409),
    ),
    recall=_read,
    versioned=True,
)
def change_status(request: HttpRequest, beneficiary_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.StatusChange)
    row = records.change_status(
        current_user(request),
        beneficiary_id,
        if_match(request),
        body.status,
        effective_on=body.effective_on,
        note=body.note,
    )
    return _respond(row)

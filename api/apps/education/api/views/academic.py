from __future__ import annotations

import uuid
from typing import cast

from django.http import HttpRequest, JsonResponse

from apps.education.api import schemas as s
from apps.education.models import AcademicRecord, GraduateProfile
from apps.education.services import academic
from apps.identity.api.decorators import current_user
from apps.identity.api.endpoints import disclose, reads, versioned_response, writes
from apps.identity.api.routing import EndpointSpec, parse_body, parse_query, respond
from apps.identity.api.schemas import CursorQuery
from apps.identity.domain.policy import Action
from apps.platform.http.etag import if_match

TAG = "education"


def _record(row: AcademicRecord) -> s.AcademicRecordResponse:
    return s.AcademicRecordResponse(
        id=row.id,
        version=row.revision,
        beneficiary_id=row.beneficiary_id,
        supersedes_id=row.supersedes_id,
        academic_year=row.academic_year,
        term=row.term,
        level=row.level,
        recorded_on=row.recorded_on,
        subjects_recorded=row.subjects_recorded,
        average_grade=row.average_grade,
        grade_label=row.grade_label,
        grade_points=row.grade_points,
        position=row.position,
        total_in_class=row.total_in_class,
        notes=row.notes,
        is_withdrawn=row.is_withdrawn,
        change_reason=row.change_reason,
        recorded_by_id=row.recorded_by_id,
        recorded_by_name=row.recorded_by.display_name,
        created_at=row.created_at,
    )


def _respond_record(row: AcademicRecord, status: int = 200) -> JsonResponse:
    return versioned_response(_record(row), row.revision, status)


def _read_record(request: HttpRequest, kept_id: uuid.UUID, /, beneficiary_id: uuid.UUID, **_: object) -> JsonResponse:
    row = academic.get_academic_record(current_user(request), beneficiary_id, kept_id)
    disclose(request, "academic_record", [row.pk])
    return _respond_record(row)


def _results(body: s.TermResultsBody) -> academic.TermResults:
    return academic.TermResults(**body.model_dump(include=set(s.TermResultsBody.model_fields)))


@reads(
    Action.EDUCATION_VIEW,
    EndpointSpec(
        "listAcademicRecords",
        "The current results of each term, newest first.",
        TAG,
        s.AcademicRecordPage,
        query=CursorQuery,
        errors=(404,),
    ),
)
def list_records(request: HttpRequest, beneficiary_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = academic.list_academic_records(current_user(request), beneficiary_id, cursor=query.cursor, limit=query.limit)
    disclose(request, "academic_record", [row.pk for row in page.items])
    return respond(s.AcademicRecordPage(items=[_record(row) for row in page.items], next_cursor=page.next_cursor))


@reads(
    Action.EDUCATION_VIEW,
    EndpointSpec(
        "listAcademicRecordVersions",
        "Every version of one term's results, newest first.",
        TAG,
        s.AcademicRecordPage,
        query=CursorQuery,
        errors=(404,),
    ),
)
def list_record_versions(request: HttpRequest, beneficiary_id: uuid.UUID, record_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = academic.list_revisions(
        current_user(request), beneficiary_id, record_id, cursor=query.cursor, limit=query.limit
    )
    disclose(request, "academic_record", [row.pk for row in page.items])
    return respond(s.AcademicRecordPage(items=[_record(row) for row in page.items], next_cursor=page.next_cursor))


@writes(
    Action.BENEFICIARY_EDIT,
    EndpointSpec(
        "addAcademicRecord",
        "Record a term's results.",
        TAG,
        s.AcademicRecordResponse,
        status=201,
        request=s.AcademicRecordCreate,
        errors=(404, 409),
    ),
    recall=_read_record,
)
def add_record(request: HttpRequest, beneficiary_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.AcademicRecordCreate)
    row = academic.add_academic_record(
        current_user(request), beneficiary_id, body.academic_year, body.term, _results(body)
    )
    return _respond_record(row, 201)


@writes(
    Action.BENEFICIARY_EDIT,
    EndpointSpec(
        "correctAcademicRecord",
        "Replace a term's results with a corrected version. The earlier version is kept.",
        TAG,
        s.AcademicRecordResponse,
        status=201,
        request=s.AcademicRecordCorrection,
        errors=(404, 409),
    ),
    recall=_read_record,
    versioned=True,
)
def correct_record(request: HttpRequest, beneficiary_id: uuid.UUID, record_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.AcademicRecordCorrection)
    row = academic.correct_academic_record(
        current_user(request), beneficiary_id, record_id, if_match(request), _results(body), body.reason
    )
    return _respond_record(row, 201)


@writes(
    Action.BENEFICIARY_EDIT,
    EndpointSpec(
        "withdrawAcademicRecord",
        "Withdraw results that should not have been recorded. Every version is kept.",
        TAG,
        s.AcademicRecordResponse,
        request=s.Withdrawal,
        errors=(404, 409),
    ),
    recall=_read_record,
    versioned=True,
)
def withdraw_record(request: HttpRequest, beneficiary_id: uuid.UUID, record_id: uuid.UUID) -> JsonResponse:
    reason = parse_body(request, s.Withdrawal).reason
    row = academic.withdraw_academic_record(current_user(request), beneficiary_id, record_id, if_match(request), reason)
    return _respond_record(row)


def _respond_profile(row: GraduateProfile, status: int = 200) -> JsonResponse:
    payload = s.GraduateProfileResponse(
        id=row.id,
        version=row.version,
        beneficiary_id=row.beneficiary_id,
        kcse_year=row.kcse_year,
        enrolments=[s.Enrolment(**item) for item in row.enrolments],
        follow_up_reason=row.follow_up_reason,
        follow_up_owner_id=row.follow_up_owner_id,
        updated_at=row.updated_at,
    )
    return versioned_response(payload, row.version, status)


def _read_profile(request: HttpRequest, _: uuid.UUID, /, beneficiary_id: uuid.UUID) -> JsonResponse:
    return cast(JsonResponse, get_profile(request, beneficiary_id))


@reads(
    Action.EDUCATION_VIEW,
    EndpointSpec(
        "getGraduateProfile",
        "What staff know of a graduate's studies after school.",
        TAG,
        s.GraduateProfileResponse,
        errors=(404,),
    ),
    etag=True,
)
def get_profile(request: HttpRequest, beneficiary_id: uuid.UUID) -> JsonResponse:
    row = academic.get_graduate_profile(current_user(request), beneficiary_id)
    disclose(request, "graduate_profile", [row.pk])
    return _respond_profile(row)


@writes(
    Action.BENEFICIARY_EDIT,
    EndpointSpec(
        "createGraduateProfile",
        "Start a graduate's profile.",
        TAG,
        s.GraduateProfileResponse,
        status=201,
        request=s.GraduateProfileCreate,
        errors=(404, 409),
    ),
    recall=_read_profile,
)
def create_profile(request: HttpRequest, beneficiary_id: uuid.UUID) -> JsonResponse:
    values = cast(academic.GraduateChanges, parse_body(request, s.GraduateProfileCreate).model_dump())
    row = academic.save_graduate_profile(current_user(request), beneficiary_id, None, values)
    return _respond_profile(row, 201)


@writes(
    Action.BENEFICIARY_EDIT,
    EndpointSpec(
        "updateGraduateProfile",
        "Change a graduate's profile.",
        TAG,
        s.GraduateProfileResponse,
        request=s.GraduateProfileUpdate,
        errors=(404, 409),
    ),
    recall=_read_profile,
    versioned=True,
)
def update_profile(request: HttpRequest, beneficiary_id: uuid.UUID) -> JsonResponse:
    values = cast(academic.GraduateChanges, parse_body(request, s.GraduateProfileUpdate).sent())
    row = academic.save_graduate_profile(current_user(request), beneficiary_id, if_match(request), values)
    return _respond_profile(row)

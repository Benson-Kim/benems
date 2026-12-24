from __future__ import annotations

import uuid
from typing import cast

from django.http import HttpRequest, JsonResponse

from apps.identity.api.decorators import current_user
from apps.identity.api.endpoints import ArchiveRequest, reads, versioned_response, writes
from apps.identity.api.routing import EndpointSpec, parse_body, parse_query, respond
from apps.identity.api.schemas import EmptyRequest
from apps.identity.domain.policy import Action
from apps.platform.http.etag import if_match
from apps.schools.api import schemas as s
from apps.schools.models import School, SchoolCategory
from apps.schools.services import schools

TAG = "schools"


def _school(school: School) -> s.SchoolResponse:
    return s.SchoolResponse(
        id=school.id,
        version=school.version,
        code=school.code,
        name=school.name,
        category=SchoolCategory(school.category),
        county=school.county,
        school_type=school.school_type,
        archived_at=school.archived_at,
        archive_reason=school.archive_reason,
        created_at=school.created_at,
        updated_at=school.updated_at,
    )


def _respond(school: School, status: int = 200) -> JsonResponse:
    return versioned_response(_school(school), school.version, status)


def _read(request: HttpRequest, school_id: uuid.UUID, /, **_: object) -> JsonResponse:
    return _respond(schools.get_school(current_user(request), school_id))


@reads(
    Action.SCHOOL_VIEW,
    EndpointSpec("listSchools", "The schools you can see, by name.", TAG, s.SchoolPage, query=s.SchoolQuery),
    sensitive=False,
)
def list_schools(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, s.SchoolQuery)
    page = schools.list_schools(
        current_user(request), search=query.search, archived=query.archived, cursor=query.cursor, limit=query.limit
    )
    return respond(s.SchoolPage(items=[_school(row) for row in page.items], next_cursor=page.next_cursor))


@writes(
    Action.SCHOOL_MANAGE,
    EndpointSpec(
        "createSchool",
        "Add a school. A name that is not a registered scope is registered too, which needs that authority.",
        TAG,
        s.SchoolResponse,
        status=201,
        request=s.SchoolCreate,
        errors=(409,),
    ),
    recall=_read,
    sensitive=False,
)
def create_school(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.SchoolCreate)
    school = schools.create_school(
        current_user(request),
        schools.SchoolDetails(
            code=body.code, name=body.name, category=body.category, county=body.county, school_type=body.school_type
        ),
    )
    return _respond(school, 201)


@reads(
    Action.SCHOOL_VIEW,
    EndpointSpec("getSchool", "One school.", TAG, s.SchoolResponse, errors=(404,)),
    etag=True,
    sensitive=False,
)
def get_school(request: HttpRequest, school_id: uuid.UUID) -> JsonResponse:
    return _read(request, school_id)


@writes(
    Action.SCHOOL_MANAGE,
    EndpointSpec(
        "updateSchool",
        "Change a school's details. Its code is fixed, and renaming it needs the authority to manage scopes.",
        TAG,
        s.SchoolResponse,
        request=s.SchoolUpdate,
        errors=(404, 409),
    ),
    recall=_read,
    sensitive=False,
    versioned=True,
)
def update_school(request: HttpRequest, school_id: uuid.UUID) -> JsonResponse:
    changes = cast(schools.SchoolChanges, parse_body(request, s.SchoolUpdate).sent())
    return _respond(schools.update_school(current_user(request), school_id, if_match(request), changes))


@writes(
    Action.SCHOOL_MANAGE,
    EndpointSpec(
        "archiveSchool",
        "Archive a school that has no active beneficiaries.",
        TAG,
        s.SchoolResponse,
        request=ArchiveRequest,
        errors=(404, 409),
    ),
    recall=_read,
    sensitive=False,
    versioned=True,
)
def archive_school(request: HttpRequest, school_id: uuid.UUID) -> JsonResponse:
    reason = parse_body(request, ArchiveRequest).reason
    return _respond(schools.archive_school(current_user(request), school_id, if_match(request), reason))


@writes(
    Action.SCHOOL_MANAGE,
    EndpointSpec(
        "restoreSchool",
        "Restore an archived school.",
        TAG,
        s.SchoolResponse,
        request=EmptyRequest,
        errors=(404, 409),
    ),
    recall=_read,
    sensitive=False,
    versioned=True,
)
def restore_school(request: HttpRequest, school_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    return _respond(schools.restore_school(current_user(request), school_id, if_match(request)))

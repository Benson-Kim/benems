from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse

from apps.beneficiaries.domain.values import ObservationAudience, ObservationTone
from apps.beneficiaries.models import BeneficiaryObservation
from apps.education.api import schemas as s
from apps.education.services import observations
from apps.identity.api.decorators import current_user
from apps.identity.api.endpoints import ArchiveRequest, disclose, reads, versioned_response, writes
from apps.identity.api.routing import EndpointSpec, parse_body, parse_query, respond
from apps.identity.api.schemas import CursorQuery
from apps.identity.domain.policy import Action
from apps.platform.http.etag import if_match

TAG = "education"


def _observation(row: BeneficiaryObservation) -> s.ObservationResponse:
    academic_year, term = row.observed_term or (None, None)
    return s.ObservationResponse(
        id=row.id,
        version=row.version,
        beneficiary_id=row.beneficiary_id,
        academic_record_id=row.academic_record_id,
        academic_year=academic_year,
        term=term,
        tone=ObservationTone(row.tone),
        title=row.title,
        description=row.description,
        category=row.category,
        subject=row.subject,
        audience=ObservationAudience(row.audience),
        observed_on=row.observed_on,
        author_id=row.author_id,
        author_name=row.author.display_name,
        archived_at=row.archived_at,
        created_at=row.created_at,
    )


def _respond_observation(row: BeneficiaryObservation, status: int = 200) -> JsonResponse:
    return versioned_response(_observation(row), row.version, status)


def _read(request: HttpRequest, observation_id: uuid.UUID, /, beneficiary_id: uuid.UUID, **_: object) -> JsonResponse:
    row = observations.get_observation(current_user(request), beneficiary_id, observation_id)
    disclose(request, "observation", [row.pk])
    return _respond_observation(row)


@reads(
    Action.EDUCATION_VIEW,
    EndpointSpec(
        "listObservations",
        "Observations about a beneficiary that you may read, newest first.",
        TAG,
        s.ObservationPage,
        query=CursorQuery,
        errors=(404,),
    ),
)
def list_observations(request: HttpRequest, beneficiary_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = observations.list_observations(current_user(request), beneficiary_id, cursor=query.cursor, limit=query.limit)
    disclose(request, "observation", [row.pk for row in page.items])
    return respond(s.ObservationPage(items=[_observation(row) for row in page.items], next_cursor=page.next_cursor))


@writes(
    Action.EDUCATION_RECORD,
    EndpointSpec(
        "addObservation",
        "Record an observation about a beneficiary.",
        TAG,
        s.ObservationResponse,
        status=201,
        request=s.ObservationCreate,
        errors=(404, 409),
    ),
    recall=_read,
)
def add_observation(request: HttpRequest, beneficiary_id: uuid.UUID) -> JsonResponse:
    details = observations.ObservationDetails(**parse_body(request, s.ObservationCreate).model_dump())
    return _respond_observation(observations.add_observation(current_user(request), beneficiary_id, details), 201)


@writes(
    Action.EDUCATION_RECORD,
    EndpointSpec(
        "archiveObservation",
        "Archive an observation with a reason. Only its author or a records steward may.",
        TAG,
        s.ObservationResponse,
        request=ArchiveRequest,
        errors=(404, 409),
    ),
    recall=_read,
    versioned=True,
)
def archive_observation(request: HttpRequest, beneficiary_id: uuid.UUID, observation_id: uuid.UUID) -> JsonResponse:
    reason = parse_body(request, ArchiveRequest).reason
    row = observations.archive_observation(
        current_user(request), beneficiary_id, observation_id, if_match(request), reason
    )
    return _respond_observation(row)

from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse
from django.utils import timezone

from apps.donors.api import schemas as s
from apps.donors.domain.values import SnapshotStatus
from apps.donors.models import DRAFT_LIFETIME, DonorImpactSnapshot
from apps.donors.services import snapshots
from apps.identity.api.decorators import Recall, current_user
from apps.identity.api.endpoints import RateLimit, disclose, reads, writes
from apps.identity.api.routing import EndpointSpec, parse_body, parse_query, respond
from apps.identity.api.schemas import CursorQuery, EmptyRequest
from apps.identity.domain.policy import Action
from apps.publications.api.figures import tables_of, total_of
from apps.publications.domain.figures import THRESHOLD

TAG = "Donors"
PREPARED_PER_DAY = 20
DAY = 24 * 3600


def impact_of(row: DonorImpactSnapshot) -> s.ImpactFigures:
    return s.ImpactFigures(
        id=row.pk,
        funded_programme_id=row.funded_programme_id,
        title=row.title,
        coverage=row.coverage,
        definition_version=row.definition_version,
        as_of=row.prepared_at,
        published_at=row.published_at,
        total=total_of(row.figures),
        tables=tables_of(row.figures),
    )


def _snapshot(row: DonorImpactSnapshot) -> s.SnapshotResponse:
    status = SnapshotStatus(row.status)
    return s.SnapshotResponse(
        id=row.pk,
        status=status,
        prepared_by_id=row.prepared_by_id,
        published_by_id=row.published_by_id,
        expires_at=row.prepared_at + DRAFT_LIFETIME if status is SnapshotStatus.DRAFT else None,
        figures=impact_of(row),
    )


def _recall_as(action: Action) -> Recall:
    def recall(request: HttpRequest, kept_id: uuid.UUID, /, **_: object) -> JsonResponse:
        row = snapshots.find_snapshot(current_user(request), action, kept_id, now=timezone.now())
        disclose(request, snapshots.SNAPSHOT, [row.pk])
        return respond(_snapshot(row))

    return recall


@reads(
    Action.DONOR_VIEW,
    EndpointSpec(
        "listImpactSnapshots",
        "Figures prepared for a donor, newest first",
        TAG,
        s.SnapshotPage,
        query=CursorQuery,
        errors=(404,),
    ),
)
def list_snapshots(request: HttpRequest, donor_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = snapshots.list_snapshots(
        current_user(request), donor_id, cursor=query.cursor, limit=query.limit, now=timezone.now()
    )
    disclose(request, snapshots.SNAPSHOT, [row.pk for row in page.items])
    return respond(
        s.SnapshotPage(
            smallest_group=THRESHOLD, items=[_snapshot(row) for row in page.items], next_cursor=page.next_cursor
        )
    )


@writes(
    Action.DONOR_FIGURES_PREPARE,
    EndpointSpec(
        "prepareImpactSnapshot",
        "Count the people a funded programme reaches, hiding every figure that could point at fewer than five",
        TAG,
        s.SnapshotResponse,
        status=201,
        request=s.SnapshotCreate,
        errors=(404, 409, 429),
    ),
    recall=_recall_as(Action.DONOR_FIGURES_PREPARE),
    limit=RateLimit("donor-figures", PREPARED_PER_DAY, DAY),
)
def prepare_snapshot(request: HttpRequest, donor_id: uuid.UUID) -> JsonResponse:
    programme_id = parse_body(request, s.SnapshotCreate).funded_programme_id
    row = snapshots.prepare_snapshot(current_user(request), donor_id, programme_id, now=timezone.now())
    return respond(_snapshot(row), status=201)


@writes(
    Action.DONOR_FIGURES_PUBLISH,
    EndpointSpec(
        "publishImpactSnapshot",
        "Show a draft to the donor. Takes someone other than its preparer.",
        TAG,
        s.SnapshotResponse,
        request=EmptyRequest,
        errors=(404, 409),
    ),
    recall=_recall_as(Action.DONOR_FIGURES_PUBLISH),
    step_up=True,
)
def publish_snapshot(request: HttpRequest, donor_id: uuid.UUID, snapshot_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    return respond(
        _snapshot(snapshots.publish_snapshot(current_user(request), donor_id, snapshot_id, now=timezone.now()))
    )


@writes(
    Action.DONOR_VIEW,
    EndpointSpec(
        "discardImpactSnapshot",
        "Discard a draft. Later figures are still compared with it.",
        TAG,
        s.SnapshotResponse,
        request=EmptyRequest,
        errors=(404, 409),
    ),
    recall=_recall_as(Action.DONOR_VIEW),
)
def discard_snapshot(request: HttpRequest, donor_id: uuid.UUID, snapshot_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    return respond(
        _snapshot(snapshots.discard_snapshot(current_user(request), donor_id, snapshot_id, now=timezone.now()))
    )

from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse

from apps.identity.api.decorators import (
    Recall,
    actor_context,
    current_user,
    idempotent_endpoint,
    rate_limited,
    require_authenticated,
    require_policy,
    require_step_up_mfa,
)
from apps.identity.api.endpoints import RateLimit, disclose, writes
from apps.identity.api.routing import EndpointSpec, endpoint, parse_body, parse_query, respond
from apps.identity.api.schemas import CursorQuery, EmptyRequest
from apps.identity.api.views.common import requester_key
from apps.identity.domain.policy import Action
from apps.identity.http.compartment import own_account_only
from apps.platform.services.rls import rls_transaction
from apps.publications.api import schemas as s
from apps.publications.domain.figures import SUPPRESSED, THRESHOLD
from apps.publications.domain.sources import all_sources
from apps.publications.models import DRAFT_LIFETIME, PublicationSnapshot
from apps.publications.services import snapshots

TAG = "Public figures"
PREPARED_PER_DAY = 10
READS_PER_HOUR = 600
HOUR = 3600
DAY = 24 * HOUR


def _figure(label: str, value: int | None) -> s.Figure:
    return s.Figure(label=label, value=value, text=SUPPRESSED if value is None else str(value))


def _figures(snapshot: PublicationSnapshot) -> s.PublicFigures:
    return s.PublicFigures(
        source=snapshot.source,
        title=snapshot.title,
        coverage=snapshot.coverage,
        definition_version=snapshot.definition_version,
        as_of=snapshot.prepared_at,
        published_at=snapshot.published_at,
        total=_figure("Total", snapshot.figures["total"]),
        tables=[
            s.FigureTable(
                key=table["key"],
                title=table["title"],
                definition=table["definition"],
                cells=[_figure(cell["label"], cell["value"]) for cell in table["cells"]],
            )
            for table in snapshot.figures["tables"]
        ],
    )


def _publication(snapshot: PublicationSnapshot) -> s.PublicationResponse:
    is_draft = snapshot.status == PublicationSnapshot.Status.DRAFT
    return s.PublicationResponse(
        id=snapshot.id,
        status=s.PublicationStatus(snapshot.status),
        prepared_by_id=snapshot.prepared_by_id,
        published_by_id=snapshot.published_by_id,
        expires_at=snapshot.prepared_at + DRAFT_LIFETIME if is_draft else None,
        figures=_figures(snapshot),
    )


@own_account_only
@endpoint(EndpointSpec("listPublicFigures", "The newest published figures", TAG, s.PublicFiguresList))
@require_authenticated
@rate_limited("public-figures", READS_PER_HOUR, HOUR, requester_key)
def public_figures(request: HttpRequest) -> JsonResponse:
    with rls_transaction(actor_context(request)):
        current = snapshots.current_figures()
    return respond(s.PublicFiguresList(smallest_group=THRESHOLD, items=[_figures(item) for item in current]))


@endpoint(EndpointSpec("listPublicationSources", "What figures can be prepared about", TAG, s.SourceList))
@require_authenticated
@require_policy(Action.PUBLICATION_PREPARE)
def sources(request: HttpRequest) -> JsonResponse:
    return respond(
        s.SourceList(
            items=[
                s.SourceResponse(
                    key=item.key,
                    title=item.title,
                    coverage=item.coverage,
                    definition_version=item.definition_version,
                )
                for item in all_sources()
            ]
        )
    )


@endpoint(EndpointSpec("listPublications", "Drafts and published figures", TAG, s.PublicationList, query=CursorQuery))
@require_authenticated
def index(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = snapshots.list_snapshots(current_user(request), cursor=query.cursor, limit=query.limit)
    return respond(s.PublicationList(items=[_publication(item) for item in page.items], next_cursor=page.next_cursor))


def _recall_as(action: Action | None) -> Recall:
    def recall(request: HttpRequest, kept_id: uuid.UUID, /, **_: object) -> JsonResponse:
        snapshot = snapshots.recall_snapshot(current_user(request), kept_id, action)
        disclose(request, "publication", [snapshot.pk])
        return respond(_publication(snapshot))

    return recall


@writes(
    Action.PUBLICATION_PREPARE,
    EndpointSpec(
        "preparePublication",
        "Count people today and hide every group that is too small",
        TAG,
        s.PublicationResponse,
        status=201,
        request=s.PublicationCreate,
        errors=(404,),
    ),
    recall=_recall_as(Action.PUBLICATION_PREPARE),
    limit=RateLimit("publication-prepare", PREPARED_PER_DAY, DAY),
)
def prepare(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.PublicationCreate)
    return respond(_publication(snapshots.prepare_figures(current_user(request), body.source)), status=201)


@endpoint(EndpointSpec("getPublication", "One set of figures", TAG, s.PublicationResponse, errors=(404,)))
@require_authenticated
def detail(request: HttpRequest, publication_id: uuid.UUID) -> JsonResponse:
    return respond(_publication(snapshots.find_snapshot(current_user(request), publication_id)))


@writes(
    Action.PUBLICATION_PUBLISH,
    EndpointSpec(
        "publishPublication",
        "Publish figures someone else prepared",
        TAG,
        s.PublicationResponse,
        request=EmptyRequest,
        errors=(404, 409),
    ),
    recall=_recall_as(Action.PUBLICATION_PUBLISH),
    step_up=True,
)
def publish(request: HttpRequest, publication_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    return respond(_publication(snapshots.publish_figures(current_user(request), publication_id)))


@endpoint(
    EndpointSpec(
        "discardPublication",
        "Discard a draft",
        TAG,
        s.PublicationResponse,
        request=EmptyRequest,
        errors=(404, 409, 428),
    )
)
@require_authenticated
@require_step_up_mfa()
@idempotent_endpoint(recall=_recall_as(None))
def discard(request: HttpRequest, publication_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    return respond(_publication(snapshots.discard_figures(current_user(request), publication_id)))

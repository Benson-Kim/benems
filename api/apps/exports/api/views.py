from __future__ import annotations

import uuid
from datetime import datetime

from django.http import HttpRequest, HttpResponseBase, JsonResponse
from django.utils import timezone

from apps.exports.api import schemas as s
from apps.exports.domain.datasets import Sensitivity
from apps.exports.models import Export, ExportFormat
from apps.exports.services import downloads, lists, requests
from apps.exports.services.rendering import FORMATS
from apps.filestore.responses import attachment
from apps.filestore.storage import object_storage
from apps.identity.api.decorators import (
    current_user,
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

TAG = "Exports"
REQUESTS_PER_HOUR = 30
DOWNLOADS_PER_HOUR = 60
HOUR = 3600


def _export(export: Export, now: datetime) -> s.ExportResponse:
    return s.ExportResponse(
        id=export.id,
        dataset=export.dataset,
        dataset_label=export.dataset_label,
        columns=[column["label"] for column in export.columns],
        format=ExportFormat(export.format),
        purpose=export.purpose,
        sensitivity=Sensitivity(export.sensitivity),
        row_count=export.row_count,
        personal_records=export.personal_records,
        approval_required=export.approval_required,
        status=s.ExportStatus(export.status_at(now)),
        requested_by_id=export.requested_by_id,
        approved_by_id=export.approved_by_id,
        declined_by_id=export.declined_by_id,
        decision_note=export.decision_note,
        created_at=export.created_at,
        decided_at=export.decided_at,
        expires_at=export.expires_at,
        file_size=export.file_size,
        download_count=export.download_count,
    )


@endpoint(EndpointSpec("listExportDatasets", "What this person can ask to export", TAG, s.DatasetList))
@require_authenticated
@require_policy(Action.EXPORT_REQUEST)
def datasets(request: HttpRequest) -> JsonResponse:
    offered = lists.offered_datasets(current_user(request), timezone.now())
    items = [
        s.DatasetResponse(
            key=source.key,
            label=source.label,
            row_scope=source.row_scope,
            columns=[
                s.ColumnResponse(key=column.key, label=column.label, sensitivity=column.sensitivity)
                for column in source.columns
            ],
            withheld=list(source.withheld),
        )
        for source in offered
    ]
    return respond(s.DatasetList(items=items))


@endpoint(EndpointSpec("listExports", "The exports this person asked for", TAG, s.ExportList, query=CursorQuery))
@require_authenticated
def index(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = lists.list_own_exports(current_user(request), cursor=query.cursor, limit=query.limit)
    now = timezone.now()
    return respond(s.ExportList(items=[_export(item, now) for item in page.items], next_cursor=page.next_cursor))


def _recalled(request: HttpRequest, export: Export) -> JsonResponse:
    disclose(request, "export", [export.pk])
    return respond(_export(export, timezone.now()))


def _recall_request(request: HttpRequest, kept_id: uuid.UUID, /, **_: object) -> JsonResponse:
    return _recalled(request, downloads.find_requested_export(current_user(request), kept_id))


def _recall_decision(request: HttpRequest, kept_id: uuid.UUID, /, **_: object) -> JsonResponse:
    return _recalled(request, requests.find_decided_export(current_user(request), kept_id))


@writes(
    Action.EXPORT_REQUEST,
    EndpointSpec(
        "createExport",
        "Ask for an export; large or sensitive ones wait for a second person",
        TAG,
        s.ExportResponse,
        status=201,
        request=s.ExportCreate,
        errors=(404,),
    ),
    recall=_recall_request,
    step_up=True,
    limit=RateLimit("export-request", REQUESTS_PER_HOUR, HOUR),
)
def create(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.ExportCreate)
    export = requests.request_export(
        current_user(request),
        requests.ExportRequest(
            dataset=body.dataset, format=body.format, purpose=body.purpose, columns=tuple(body.columns)
        ),
    )
    return respond(_export(export, timezone.now()), status=201)


@endpoint(
    EndpointSpec(
        "listExportApprovals", "Exports waiting for this person's decision", TAG, s.ExportList, query=CursorQuery
    )
)
@require_authenticated
@require_policy(Action.EXPORT_APPROVE)
def approvals(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    now = timezone.now()
    page = lists.list_waiting_exports(current_user(request), now=now, cursor=query.cursor, limit=query.limit)
    return respond(s.ExportList(items=[_export(item, now) for item in page.items], next_cursor=page.next_cursor))


@endpoint(EndpointSpec("getExport", "One of this person's exports", TAG, s.ExportResponse, errors=(404,)))
@require_authenticated
def detail(request: HttpRequest, export_id: uuid.UUID) -> JsonResponse:
    return respond(_export(downloads.find_own_export(current_user(request), export_id), timezone.now()))


@writes(
    Action.EXPORT_APPROVE,
    EndpointSpec(
        "approveExport",
        "Approve someone else's export",
        TAG,
        s.ExportResponse,
        request=s.ExportDecision,
        errors=(404, 409),
    ),
    recall=_recall_decision,
    step_up=True,
)
def approve(request: HttpRequest, export_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.ExportDecision)
    return respond(_export(requests.approve_export(current_user(request), export_id, body.note), timezone.now()))


@writes(
    Action.EXPORT_APPROVE,
    EndpointSpec(
        "declineExport",
        "Decline someone else's export",
        TAG,
        s.ExportResponse,
        request=s.ExportDecision,
        errors=(404, 409),
    ),
    recall=_recall_decision,
    step_up=True,
)
def decline(request: HttpRequest, export_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.ExportDecision)
    return respond(_export(requests.decline_export(current_user(request), export_id, body.note), timezone.now()))


@endpoint(
    EndpointSpec(
        "downloadExport",
        "Download a finished export",
        TAG,
        None,
        request=EmptyRequest,
        response_media=tuple(sorted(rule.mime.partition(";")[0] for rule in FORMATS.values())),
        errors=(404, 409, 428),
    )
)
@require_authenticated
@require_step_up_mfa()
@rate_limited("export-download", DOWNLOADS_PER_HOUR, HOUR, requester_key)
def download(request: HttpRequest, export_id: uuid.UUID) -> HttpResponseBase:
    parse_body(request, EmptyRequest)
    export = downloads.open_export(current_user(request), export_id)
    rule = FORMATS[ExportFormat(export.format)]
    return attachment(
        object_storage(),
        export.output_key,
        file_name=f"{export.dataset}-{export.created_at:%Y-%m-%d}{rule.extension}",
        content_type=rule.mime,
        size=export.file_size or 0,
    )

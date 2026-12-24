from __future__ import annotations

import uuid
from typing import cast

from django.http import HttpRequest, JsonResponse
from django.utils import timezone

from apps.identity.api.decorators import (
    actor_context,
    current_user,
    idempotent_endpoint,
    require_authenticated,
    require_policy,
    require_step_up_mfa,
)
from apps.identity.api.routing import EndpointSpec, endpoint, parse_body, parse_query, respond
from apps.identity.api.schemas import EmptyRequest, PageQuery
from apps.identity.domain.policy import Action
from apps.imports.api import schemas as s
from apps.imports.models import ImportBatch, ImportRow
from apps.imports.services import batches
from apps.platform.services.paging import Page
from apps.platform.services.rls import rls_transaction
from apps.platform.services.sensitive_reads import guard_sensitive_read


def _batch(batch: ImportBatch, counts: dict[str, int]) -> s.ImportResponse:
    return s.ImportResponse(
        id=batch.id,
        kind=batch.kind,
        source=batch.source,
        status=cast(s.ImportStatus, batch.status),
        row_count=batch.row_count,
        preview_digest=batch.preview_digest,
        counts=counts,
        uploaded_by_id=batch.uploaded_by_id,
        committed_by_id=batch.committed_by_id,
        created_at=batch.created_at,
        previewed_at=batch.previewed_at,
        closed_at=batch.closed_at,
    )


def _one(batch: ImportBatch, status: int = 200) -> JsonResponse:
    return respond(_batch(batch, batches.row_counts([batch.pk]).get(batch.pk, {})), status=status)


def _row(row: ImportRow) -> s.ImportRowResponse:
    return s.ImportRowResponse(
        row_number=row.row_number,
        source_key=row.source_key,
        values=row.values,
        cleaned_fields=row.cleaned_fields,
        errors=[s.ImportRowError(**error) for error in row.errors],
        action=cast(s.RowAction, row.action),
        target_id=row.target_id,
    )


@endpoint(EndpointSpec("listImports", "Imports, newest first.", "imports", s.ImportListResponse, query=PageQuery))
@require_authenticated
@require_policy(Action.IMPORT_MANAGE)
def list_imports(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, PageQuery)
    page = batches.list_batches(current_user(request), Page(offset=query.offset, limit=query.limit), now=timezone.now())
    counts = batches.row_counts([item.pk for item in page.items])
    return respond(
        s.ImportListResponse(
            items=[_batch(item, counts.get(item.pk, {})) for item in page.items], next_offset=page.next_offset
        )
    )


@endpoint(
    EndpointSpec(
        "createImport",
        "Start an import. Nothing is applied until someone else commits it.",
        "imports",
        s.ImportResponse,
        status=201,
        request=s.ImportCreate,
    )
)
@require_authenticated
@require_policy(Action.IMPORT_MANAGE)
@idempotent_endpoint
def create_import(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.ImportCreate)
    return _one(batches.create_batch(current_user(request), body.kind, body.source, now=timezone.now()), status=201)


@endpoint(EndpointSpec("getImport", "One import.", "imports", s.ImportResponse, errors=(404,)))
@require_authenticated
@require_policy(Action.IMPORT_MANAGE)
def get_import(request: HttpRequest, import_id: uuid.UUID) -> JsonResponse:
    return _one(batches.get_batch(current_user(request), import_id, now=timezone.now()))


@endpoint(
    EndpointSpec(
        "listImportRows",
        "Rows as they were stored after cleaning, with what applying each one would do.",
        "imports",
        s.ImportRowListResponse,
        query=s.ImportRowQuery,
        errors=(404, 428),
    )
)
@require_authenticated
@require_policy(Action.IMPORT_MANAGE)
def list_import_rows(request: HttpRequest, import_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, s.ImportRowQuery)
    user = current_user(request)
    page, now = Page(offset=query.offset, limit=query.limit), timezone.now()
    with rls_transaction(actor_context(request)):
        rows = batches.list_rows(user, import_id, page, action=query.action or "", now=now)
        guard_sensitive_read(
            actor_id=user.pk, resource_type="import_row", record_ids=[str(row.pk) for row in rows.items]
        )
        batches.record_rows_read(user, import_id, page, len(rows.items), now=now)
    return respond(s.ImportRowListResponse(items=[_row(row) for row in rows.items], next_offset=rows.next_offset))


@endpoint(
    EndpointSpec(
        "addImportRows",
        "Add rows to an open import. An earlier preview no longer counts.",
        "imports",
        s.ImportResponse,
        request=s.ImportRowsCreate,
        errors=(404,),
    )
)
@require_authenticated
@require_policy(Action.IMPORT_MANAGE)
@idempotent_endpoint
def add_import_rows(request: HttpRequest, import_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.ImportRowsCreate)
    return _one(batches.add_rows(current_user(request), import_id, body.rows, now=timezone.now()))


@endpoint(
    EndpointSpec(
        "previewImport",
        "Work out what applying would do, without doing it.",
        "imports",
        s.ImportResponse,
        request=EmptyRequest,
        errors=(404,),
    )
)
@require_authenticated
@require_policy(Action.IMPORT_MANAGE)
@idempotent_endpoint
def preview_import(request: HttpRequest, import_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    return _one(batches.preview_batch(current_user(request), import_id, now=timezone.now()))


@endpoint(
    EndpointSpec(
        "commitImport",
        "Apply every row or none. Refused to the uploader, and when anything changed since the preview.",
        "imports",
        s.ImportResponse,
        request=s.ImportCommit,
        errors=(404,),
    )
)
@require_authenticated
@require_policy(Action.IMPORT_COMMIT)
@require_step_up_mfa()
@idempotent_endpoint
def commit_import(request: HttpRequest, import_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.ImportCommit)
    return _one(batches.commit_batch(current_user(request), import_id, body.preview_digest, now=timezone.now()))


@endpoint(
    EndpointSpec(
        "discardImport",
        "Close an import without applying it.",
        "imports",
        s.ImportResponse,
        request=EmptyRequest,
        errors=(404,),
    )
)
@require_authenticated
@require_policy(Action.IMPORT_MANAGE)
@idempotent_endpoint
def discard_import(request: HttpRequest, import_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    return _one(batches.discard_batch(current_user(request), import_id, now=timezone.now()))

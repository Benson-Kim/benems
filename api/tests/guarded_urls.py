"""Endpoints that return sensitive records, wired the way an app's own views are."""

from __future__ import annotations

import json
import uuid

from django.http import HttpRequest, JsonResponse
from django.urls import path

from apps.detection.models import TrapRecord
from apps.identity.api.decorators import actor_context, current_user, idempotent_endpoint, require_authenticated
from apps.identity.api.routing import Route, dispatcher
from apps.identity.http.compartment import own_account_only
from apps.platform.domain.errors import NotFoundError
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.platform.services.sensitive_reads import guard_sensitive_read
from config.urls import urlpatterns as application_urls

CREATED = "Written before the refusal"


def _read(request: HttpRequest, ids: list[uuid.UUID]) -> JsonResponse:
    with rls_transaction(actor_context(request)):
        guard_sensitive_read(actor_id=current_user(request).pk, resource_type="record", record_ids=ids)
    return JsonResponse({"items": [str(item) for item in ids]})


@own_account_only
@require_authenticated
def list_records(request: HttpRequest) -> JsonResponse:
    return _read(request, [uuid.UUID(item) for item in request.GET["ids"].split(",")])


@own_account_only
@require_authenticated
def get_record(request: HttpRequest, record_id: uuid.UUID) -> JsonResponse:
    raise NotFoundError()


@own_account_only
@require_authenticated
@idempotent_endpoint
def write_record(request: HttpRequest) -> JsonResponse:
    body = json.loads(request.body)
    with rls_transaction(SYSTEM_CONTEXT):
        TrapRecord.objects.create(digest=uuid.uuid4().hex, placement=CREATED)
    if "missing" in body:
        raise NotFoundError()
    return _read(request, [uuid.UUID(item) for item in body["ids"]])


urlpatterns = [
    path("api/v1/records", dispatcher(Route("", "", "records", {"GET": list_records, "POST": write_record}))),
    path("api/v1/records/<uuid:record_id>", dispatcher(Route("", "", "record", {"GET": get_record}))),
    *application_urls,
]

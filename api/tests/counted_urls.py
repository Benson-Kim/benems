"""An endpoint whose every run leaves a row, and which nothing but its key keeps from running twice."""

from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse
from django.urls import path

from apps.detection.models import TrapRecord
from apps.identity.api.decorators import idempotent_endpoint, require_authenticated
from apps.identity.api.routing import Route, dispatcher
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from config.urls import urlpatterns as application_urls


@require_authenticated
@idempotent_endpoint
def add(request: HttpRequest) -> JsonResponse:
    with rls_transaction(SYSTEM_CONTEXT):
        row = TrapRecord.objects.create(digest=uuid.uuid4().hex, placement="Counted")
    return JsonResponse({"id": str(row.pk)}, status=201)


urlpatterns = [
    path("api/v1/counted", dispatcher(Route("", "", "counted", {"POST": add}))),
    *application_urls,
]

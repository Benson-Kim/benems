from __future__ import annotations

from apps.documents.api import views
from apps.identity.api.routing import Route

ROUTES: tuple[Route, ...] = (
    Route("documents", "/api/v1/documents", "documents", {"GET": views.index, "POST": views.create}),
    Route(
        "documents/<uuid:document_id>",
        "/api/v1/documents/{document_id}",
        "document-detail",
        {"GET": views.detail},
    ),
    Route(
        "documents/<uuid:document_id>/content",
        "/api/v1/documents/{document_id}/content",
        "document-content",
        {"PUT": views.upload},
    ),
    Route(
        "documents/<uuid:document_id>/download-tokens",
        "/api/v1/documents/{document_id}/download-tokens",
        "document-download-tokens",
        {"POST": views.create_download_token},
    ),
    Route(
        "documents/<uuid:document_id>/download",
        "/api/v1/documents/{document_id}/download",
        "document-download",
        {"POST": views.download},
    ),
)

from __future__ import annotations

from apps.exports.api import views
from apps.identity.api.routing import Route

ROUTES: tuple[Route, ...] = (
    Route("exports", "/api/v1/exports", "exports", {"GET": views.index, "POST": views.create}),
    Route("exports/datasets", "/api/v1/exports/datasets", "export-datasets", {"GET": views.datasets}),
    Route("exports/approvals", "/api/v1/exports/approvals", "export-approvals", {"GET": views.approvals}),
    Route("exports/<uuid:export_id>", "/api/v1/exports/{export_id}", "export-detail", {"GET": views.detail}),
    Route(
        "exports/<uuid:export_id>/approve",
        "/api/v1/exports/{export_id}/approve",
        "export-approve",
        {"POST": views.approve},
    ),
    Route(
        "exports/<uuid:export_id>/decline",
        "/api/v1/exports/{export_id}/decline",
        "export-decline",
        {"POST": views.decline},
    ),
    Route(
        "exports/<uuid:export_id>/download",
        "/api/v1/exports/{export_id}/download",
        "export-download",
        {"POST": views.download},
    ),
)

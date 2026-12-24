from __future__ import annotations

from apps.identity.api.routing import Route
from apps.publications.api import views

ROUTES: tuple[Route, ...] = (
    Route("public-figures", "/api/v1/public-figures", "public-figures", {"GET": views.public_figures}),
    Route("publications", "/api/v1/publications", "publications", {"GET": views.index, "POST": views.prepare}),
    Route("publications/sources", "/api/v1/publications/sources", "publication-sources", {"GET": views.sources}),
    Route(
        "publications/<uuid:publication_id>",
        "/api/v1/publications/{publication_id}",
        "publication-detail",
        {"GET": views.detail},
    ),
    Route(
        "publications/<uuid:publication_id>/publish",
        "/api/v1/publications/{publication_id}/publish",
        "publication-publish",
        {"POST": views.publish},
    ),
    Route(
        "publications/<uuid:publication_id>/discard",
        "/api/v1/publications/{publication_id}/discard",
        "publication-discard",
        {"POST": views.discard},
    ),
)

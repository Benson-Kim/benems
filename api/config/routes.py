"""The API route registry: every app whose endpoints live under /api/v1/ is listed here once.

Each listed module declares ``ROUTES``, a tuple of Route. The URL configuration serves exactly
``api_routes()`` and the OpenAPI document describes exactly the same routes, so an endpoint cannot be
served without being documented, and a path claimed twice stops the server from starting.
"""

from __future__ import annotations

from importlib import import_module

from apps.identity.api.routing import Route

ROUTE_MODULES: tuple[str, ...] = (
    "apps.identity.api.urls",
    "apps.documents.api.urls",
    "apps.exports.api.urls",
    "apps.publications.api.urls",
    "apps.imports.api.urls",
    "apps.retention.api.urls",
    "apps.schools.api.urls",
    "apps.beneficiaries.api.urls",
    "apps.education.api.urls",
    "apps.messaging.api.urls",
    "apps.calls.api.urls",
    "apps.scholarships.api.urls",
    "apps.teams.api.urls",
    "apps.missions.api.urls",
    "apps.finance.api.urls",
    "apps.workspaces.api.urls",
    "apps.surveys.api.urls",
    "apps.donors.api.urls",
)


def api_routes() -> tuple[Route, ...]:
    """Every registered route, in registry order. Refuses a path or name claimed twice."""
    routes: list[Route] = []
    seen_paths: dict[str, str] = {}
    seen_names: dict[str, str] = {}
    for module_name in ROUTE_MODULES:
        for route in import_module(module_name).ROUTES:
            for seen, key in ((seen_paths, route.openapi_path), (seen_names, route.name)):
                if key in seen:
                    raise ValueError(f"{key!r} is registered by both {seen[key]} and {module_name}.")
                seen[key] = module_name
            routes.append(route)
    return tuple(routes)

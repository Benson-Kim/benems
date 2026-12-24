from __future__ import annotations

from apps.identity.api.routing import Route
from apps.retention.api import views

ROUTES: tuple[Route, ...] = (
    Route("erasures", "/api/v1/erasures", "erasures", {"GET": views.list_erasures, "POST": views.request_erasure}),
    Route(
        "erasures/<uuid:erasure_id>/approve",
        "/api/v1/erasures/{erasure_id}/approve",
        "erasure-approve",
        {"POST": views.approve_erasure},
    ),
    Route(
        "erasures/<uuid:erasure_id>/reject",
        "/api/v1/erasures/{erasure_id}/reject",
        "erasure-reject",
        {"POST": views.reject_erasure},
    ),
    Route(
        "legal-holds",
        "/api/v1/legal-holds",
        "legal-holds",
        {"GET": views.list_legal_holds, "POST": views.place_legal_hold},
    ),
    Route(
        "legal-holds/<uuid:hold_id>/release",
        "/api/v1/legal-holds/{hold_id}/release",
        "legal-hold-release",
        {"POST": views.release_legal_hold},
    ),
    Route(
        "account-releases",
        "/api/v1/account-releases",
        "account-releases",
        {"GET": views.list_account_releases, "POST": views.request_account_release},
    ),
    Route(
        "account-releases/<uuid:release_id>/approve",
        "/api/v1/account-releases/{release_id}/approve",
        "account-release-approve",
        {"POST": views.approve_account_release},
    ),
    Route(
        "account-releases/<uuid:release_id>/reject",
        "/api/v1/account-releases/{release_id}/reject",
        "account-release-reject",
        {"POST": views.reject_account_release},
    ),
)

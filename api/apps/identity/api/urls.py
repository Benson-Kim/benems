"""Identity API routes, mounted at /api/v1/. ROUTES also drives the OpenAPI document."""

from __future__ import annotations

from django.urls import URLPattern, path

from apps.identity.api import views
from apps.identity.api.routing import Route, dispatcher

ROUTES: tuple[Route, ...] = (
    Route("me", "/api/v1/me", "me", {"GET": views.me}),
    Route(
        "me/access-requests",
        "/api/v1/me/access-requests",
        "my-access-requests",
        {"GET": views.list_my_access_requests},
    ),
    Route("sessions", "/api/v1/sessions", "sessions", {"GET": views.list_sessions}),
    Route(
        "sessions/revoke-others",
        "/api/v1/sessions/revoke-others",
        "sessions-revoke-others",
        {"POST": views.revoke_other_sessions},
    ),
    Route(
        "sessions/<uuid:session_id>",
        "/api/v1/sessions/{session_id}",
        "session-detail",
        {"DELETE": views.revoke_session},
    ),
    Route("auth/step-up", "/api/v1/auth/step-up", "step-up", {"POST": views.step_up}),
    Route(
        "invitations",
        "/api/v1/invitations",
        "invitations",
        {"GET": views.list_invitations, "POST": views.create_invitation},
    ),
    Route("invitations/accept", "/api/v1/invitations/accept", "invitations-accept", {"POST": views.accept_invitation}),
    Route(
        "invitations/<uuid:invitation_id>/revoke",
        "/api/v1/invitations/{invitation_id}/revoke",
        "invitation-revoke",
        {"POST": views.revoke_invitation},
    ),
    Route("grants", "/api/v1/grants", "grants", {"GET": views.list_grants, "POST": views.create_grant}),
    Route(
        "grants/<uuid:grant_id>/revoke",
        "/api/v1/grants/{grant_id}/revoke",
        "grant-revoke",
        {"POST": views.revoke_grant},
    ),
    Route(
        "mfa-recovery",
        "/api/v1/mfa-recovery",
        "mfa-recovery",
        {"GET": views.list_recoveries, "POST": views.create_recovery},
    ),
    Route(
        "mfa-recovery/<uuid:request_id>/approve",
        "/api/v1/mfa-recovery/{request_id}/approve",
        "mfa-recovery-approve",
        {"POST": views.approve_recovery},
    ),
    Route(
        "mfa-recovery/<uuid:request_id>/reject",
        "/api/v1/mfa-recovery/{request_id}/reject",
        "mfa-recovery-reject",
        {"POST": views.reject_recovery},
    ),
    Route("scopes", "/api/v1/scopes", "scopes", {"GET": views.list_scopes, "POST": views.register_scope}),
    Route(
        "access-requests",
        "/api/v1/access-requests",
        "access-requests",
        {"GET": views.list_access_requests, "POST": views.create_access_request},
    ),
    Route(
        "access-requests/<uuid:request_id>/resolve",
        "/api/v1/access-requests/{request_id}/resolve",
        "access-request-resolve",
        {"POST": views.resolve_access_request},
    ),
    Route(
        "access-requests/<uuid:request_id>/decline",
        "/api/v1/access-requests/{request_id}/decline",
        "access-request-decline",
        {"POST": views.decline_access_request},
    ),
)

app_name = "identity-api"
urlpatterns: list[URLPattern] = [path(route.pattern, dispatcher(route), name=route.name) for route in ROUTES]

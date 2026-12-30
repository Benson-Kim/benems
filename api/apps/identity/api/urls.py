"""Identity API routes, served at /api/v1/ through the registry in config.routes."""

from __future__ import annotations

from apps.identity.api.routing import Route
from apps.identity.api.views import (
    access_requests,
    account,
    accounts,
    grants,
    invitations,
    recovery,
    safeguarding,
    scopes,
    sessions,
)

ROUTES: tuple[Route, ...] = (
    Route("me", "/api/v1/me", "me", {"GET": account.me}),
    Route(
        "me/access-requests",
        "/api/v1/me/access-requests",
        "my-access-requests",
        {"GET": access_requests.list_my_access_requests},
    ),
    Route("sessions", "/api/v1/sessions", "sessions", {"GET": sessions.list_sessions}),
    Route(
        "sessions/revoke-others",
        "/api/v1/sessions/revoke-others",
        "sessions-revoke-others",
        {"POST": sessions.revoke_other_sessions},
    ),
    Route(
        "sessions/<uuid:session_id>",
        "/api/v1/sessions/{session_id}",
        "session-detail",
        {"DELETE": sessions.revoke_session},
    ),
    Route("auth/step-up", "/api/v1/auth/step-up", "step-up", {"POST": account.step_up}),
    Route(
        "invitations",
        "/api/v1/invitations",
        "invitations",
        {"GET": invitations.list_invitations, "POST": invitations.create_invitation},
    ),
    Route(
        "invitations/accept",
        "/api/v1/invitations/accept",
        "invitations-accept",
        {"POST": invitations.accept_invitation},
    ),
    Route(
        "invitations/<uuid:invitation_id>/revoke",
        "/api/v1/invitations/{invitation_id}/revoke",
        "invitation-revoke",
        {"POST": invitations.revoke_invitation},
    ),
    Route("accounts", "/api/v1/accounts", "accounts", {"GET": accounts.find_accounts}),
    Route("grants", "/api/v1/grants", "grants", {"GET": grants.list_grants, "POST": grants.create_grant}),
    Route(
        "grants/<uuid:grant_id>/revoke",
        "/api/v1/grants/{grant_id}/revoke",
        "grant-revoke",
        {"POST": grants.revoke_grant},
    ),
    Route(
        "mfa-recovery",
        "/api/v1/mfa-recovery",
        "mfa-recovery",
        {"GET": recovery.list_recoveries, "POST": recovery.create_recovery},
    ),
    Route(
        "mfa-recovery/<uuid:request_id>/approve",
        "/api/v1/mfa-recovery/{request_id}/approve",
        "mfa-recovery-approve",
        {"POST": recovery.approve_recovery},
    ),
    Route(
        "mfa-recovery/<uuid:request_id>/reject",
        "/api/v1/mfa-recovery/{request_id}/reject",
        "mfa-recovery-reject",
        {"POST": recovery.reject_recovery},
    ),
    Route(
        "safeguarding-appointments",
        "/api/v1/safeguarding-appointments",
        "safeguarding-appointments",
        {"GET": safeguarding.list_appointments, "POST": safeguarding.propose_appointment},
    ),
    Route(
        "safeguarding-appointments/<uuid:appointment_id>/approve",
        "/api/v1/safeguarding-appointments/{appointment_id}/approve",
        "safeguarding-appointment-approve",
        {"POST": safeguarding.approve_appointment},
    ),
    Route(
        "safeguarding-appointments/<uuid:appointment_id>/reject",
        "/api/v1/safeguarding-appointments/{appointment_id}/reject",
        "safeguarding-appointment-reject",
        {"POST": safeguarding.reject_appointment},
    ),
    Route("scopes", "/api/v1/scopes", "scopes", {"GET": scopes.list_scopes, "POST": scopes.register_scope}),
    Route(
        "access-requests",
        "/api/v1/access-requests",
        "access-requests",
        {"GET": access_requests.list_access_requests, "POST": access_requests.create_access_request},
    ),
    Route(
        "access-requests/<uuid:request_id>/resolve",
        "/api/v1/access-requests/{request_id}/resolve",
        "access-request-resolve",
        {"POST": access_requests.resolve_access_request},
    ),
    Route(
        "access-requests/<uuid:request_id>/decline",
        "/api/v1/access-requests/{request_id}/decline",
        "access-request-decline",
        {"POST": access_requests.decline_access_request},
    ),
)

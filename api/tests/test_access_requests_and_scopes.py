"""Access requests, retreat grants naming their event, the primary grant, invitation links and the
Origin-based CSRF check."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from django.db import IntegrityError, transaction
from django.middleware.csrf import get_token
from django.test import Client, RequestFactory
from django.utils import timezone

from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AccessRequest, AppUser, RoleGrant
from apps.identity.services.access_requests import SUBMISSIONS_PER_HOUR
from apps.identity.services.invitations import invitation_link
from apps.platform.models import AuditEvent, OutboxMessage
from apps.platform.services.crypto import unseal
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.conftest import GOOD_PASSWORD, grant, post, sign_in

pytestmark = pytest.mark.django_db
MakeUser = Callable[..., AppUser]

ACCESS = {
    "kind": "access",
    "reason": "I coordinate the Nakuru retreat this term.",
    "path": "/events/42",
    "refusal": "This record is outside your assigned operational scope.",
}


def _error(response: Any) -> dict[str, Any]:
    error: dict[str, Any] = response.json()["error"]
    return error


def _submit(client: Client, **changes: Any) -> Any:
    return post(client, "/api/v1/access-requests", {**ACCESS, **changes})


# Access requests


def test_anyone_signed_in_can_ask_and_an_administrator_resolves(make_user: MakeUser) -> None:
    requester = make_user()
    created = _submit(sign_in(requester, step_up=False))
    assert created.status_code == 201
    body = created.json()
    assert body["status"] == "submitted"
    assert body["requester_id"] == str(requester.pk)
    assert OutboxMessage.objects.filter(event_type="identity.access_requested", payload__request_id=body["id"]).exists()

    admin = sign_in(make_user(Role.ACCESS_ADMINISTRATOR))
    listed = admin.get("/api/v1/access-requests?status=submitted")
    assert [item["id"] for item in listed.json()["items"]] == [body["id"]]

    resolved = post(admin, f"/api/v1/access-requests/{body['id']}/resolve", {"note": "Granted Retreat coordinator."})
    assert resolved.status_code == 200
    assert resolved.json()["status"] == "resolved"
    again = post(admin, f"/api/v1/access-requests/{body['id']}/decline", {"note": "Changed my mind."})
    assert again.status_code == 409
    with rls_transaction(SYSTEM_CONTEXT):
        assert AuditEvent.objects.filter(action="access_request.resolved", resource_id=body["id"]).exists()


def test_an_administrator_cannot_decide_their_own_request(make_user: MakeUser) -> None:
    admin_user = make_user(Role.ACCESS_ADMINISTRATOR)
    admin = sign_in(admin_user)
    request_id = _submit(admin, kind="renewal").json()["id"]
    refused = post(admin, f"/api/v1/access-requests/{request_id}/decline", {"note": "Not needed."})
    assert refused.status_code == 403
    assert _error(refused)["details"]["policy_id"] == "pol.no-self-decision"


def test_deciding_needs_an_access_administrator_and_step_up(make_user: MakeUser) -> None:
    request_id = _submit(sign_in(make_user(), step_up=False)).json()["id"]
    viewer = sign_in(make_user(Role.LEADERSHIP_COORDINATOR))
    assert viewer.get("/api/v1/access-requests").status_code == 200
    assert post(viewer, f"/api/v1/access-requests/{request_id}/resolve", {"note": "ok then"}).status_code == 403
    stale = sign_in(make_user(Role.ACCESS_ADMINISTRATOR), step_up=False)
    refused = post(stale, f"/api/v1/access-requests/{request_id}/resolve", {"note": "ok then"})
    assert _error(refused)["code"] == "step_up_required"
    assert sign_in(make_user()).get("/api/v1/access-requests").status_code == 403


@pytest.mark.parametrize(
    "changes",
    [
        {"reason": "too short"},
        {"path": "//evil.example/x"},
        {"path": "https://evil.example"},
        {"kind": "promotion"},
        {"requester_id": str(uuid.uuid4())},
    ],
)
def test_malformed_requests_are_refused(make_user: MakeUser, changes: dict[str, str]) -> None:
    response = _submit(sign_in(make_user(), step_up=False), **changes)
    assert response.status_code == 400
    assert _error(response)["code"] == "validation_failed"


def test_one_open_request_per_page_and_a_limit_on_accepted_submissions(make_user: MakeUser) -> None:
    client = sign_in(make_user(), step_up=False)
    assert _submit(client).status_code == 201
    assert _submit(client).status_code == 409
    for index in range(SUBMISSIONS_PER_HOUR - 1):
        assert _submit(client, path=f"/events/{index}").status_code == 201
    limited = _submit(client, path="/events/last")
    assert limited.status_code == 429


def test_creating_a_request_needs_an_idempotency_key(make_user: MakeUser) -> None:
    client = sign_in(make_user(), step_up=False)
    response = client.post("/api/v1/access-requests", ACCESS, content_type="application/json")
    assert response.status_code == 400


def test_the_database_keeps_requesters_from_deciding_their_own(make_user: MakeUser) -> None:
    requester = make_user()
    with pytest.raises(IntegrityError), rls_transaction(SYSTEM_CONTEXT), transaction.atomic():
        AccessRequest.objects.create(
            requester=requester,
            kind="access",
            reason="x" * 10,
            path="/x",
            status="declined",
            decided_by=requester,
            decided_at=timezone.now(),
        )


# Retreat grants name their event

RETREAT_GRANT = {
    "role": "Retreat coordinator",
    "scope_type": "RETREAT_DAY",
    "scope_ref": "Day 2",
    "reason": "Leading the second retreat day",
}


def test_a_retreat_grant_must_name_its_event(make_user: MakeUser) -> None:
    admin = sign_in(make_user(Role.SYSTEM_ADMIN))
    target = make_user()
    missing = post(admin, "/api/v1/grants", {**RETREAT_GRANT, "user_id": str(target.pk)})
    assert missing.status_code == 400
    created = post(
        admin, "/api/v1/grants", {**RETREAT_GRANT, "user_id": str(target.pk), "parent_event_ref": "Nakuru 2027"}
    )
    assert created.status_code == 201
    assert created.json()["parent_event_ref"] == "Nakuru 2027"
    me = sign_in(target, step_up=False).get("/api/v1/me").json()
    assert me["grants"][0]["parent_event_ref"] == "Nakuru 2027"


def test_only_retreat_scopes_name_a_parent_event(make_user: MakeUser) -> None:
    admin = sign_in(make_user(Role.SYSTEM_ADMIN))
    response = post(
        admin,
        "/api/v1/grants",
        {
            "user_id": str(make_user().pk),
            "role": "Event coordinator",
            "scope_type": "EVENT",
            "scope_ref": "Nakuru 2027",
            "parent_event_ref": "Something else",
            "reason": "Coordinating the event",
        },
    )
    assert response.status_code == 400


def test_naming_a_parent_event_does_not_widen_a_scoped_administrator(make_user: MakeUser) -> None:
    scoped = make_user()
    grant(scoped, Role.ACCESS_ADMINISTRATOR, ScopeType.EVENT, scope_ref="Nakuru 2027", include_descendants=True)
    response = post(
        sign_in(scoped),
        "/api/v1/grants",
        {**RETREAT_GRANT, "user_id": str(make_user().pk), "parent_event_ref": "Nakuru 2027"},
    )
    assert response.status_code == 403


def test_the_database_requires_the_parent_event_on_retreat_grants(make_user: MakeUser) -> None:
    holder = make_user()
    with pytest.raises(IntegrityError), rls_transaction(SYSTEM_CONTEXT), transaction.atomic():
        RoleGrant.objects.create(
            user=holder, role=Role.RETREAT_COORDINATOR.value, scope_type=ScopeType.RETREAT_SESSION.value
        )


def test_a_retreat_invitation_passes_its_event_to_the_grant(make_user: MakeUser) -> None:
    admin = sign_in(make_user(Role.SYSTEM_ADMIN))
    issued = post(
        admin,
        "/api/v1/invitations",
        {
            "email": "facilitator@example.invalid",
            "intended_role": "Selected graduate facilitator",
            "scope_type": "RETREAT_SESSION",
            "scope_ref": "Session 3",
            "parent_event_ref": "Nakuru 2027",
            "reason": "Facilitating one session",
        },
    )
    assert issued.status_code == 201
    message = OutboxMessage.objects.get(event_type="identity.invitation_issued")
    token = unseal(message.payload["sealed_token"])
    accepted = Client().post(
        "/api/v1/invitations/accept", {"token": token, "password": GOOD_PASSWORD}, content_type="application/json"
    )
    assert accepted.status_code == 201
    with rls_transaction(SYSTEM_CONTEXT):
        created = RoleGrant.objects.get(user_id=accepted.json()["user_id"])
    assert (created.scope_type, created.parent_event_ref) == ("RETREAT_SESSION", "Nakuru 2027")


# The primary grant


def test_the_primary_grant_is_the_earliest_live_one_and_stays_put(make_user: MakeUser) -> None:
    user = make_user()
    now = timezone.now()
    grant(
        user,
        Role.RECORDS_STEWARD,
        created_at=now - timedelta(days=3),
        valid_until=now - timedelta(days=1),
        valid_from=now - timedelta(days=3),
    )
    first_live = grant(
        user, Role.GRADUATE, ScopeType.SCHOOL, scope_ref="Alliance High", created_at=now - timedelta(days=2)
    )
    client = sign_in(user, step_up=False)
    assert client.get("/api/v1/me").json()["primary_grant_id"] == str(first_live.pk)
    grant(user, Role.EVENT_COORDINATOR, ScopeType.EVENT, scope_ref="Nakuru 2027", created_at=now)
    body = client.get("/api/v1/me").json()
    assert body["primary_grant_id"] == str(first_live.pk)
    assert [g["created_at"] for g in body["grants"]] == sorted(g["created_at"] for g in body["grants"])


def test_grants_made_at_the_same_moment_have_a_fixed_order(make_user: MakeUser) -> None:
    user = make_user()
    moment = timezone.now() - timedelta(minutes=1)
    ids = sorted(
        str(grant(user, role, ScopeType.EVENT, scope_ref="Nakuru 2027", created_at=moment).pk)
        for role in (Role.EVENT_COORDINATOR, Role.RETREAT_COORDINATOR, Role.MISSION_COORDINATOR)
    )
    body = sign_in(user, step_up=False).get("/api/v1/me").json()
    assert [g["id"] for g in body["grants"]] == ids
    assert body["primary_grant_id"] == ids[0]


def test_an_account_with_no_live_grant_has_no_primary(make_user: MakeUser) -> None:
    assert sign_in(make_user(), step_up=False).get("/api/v1/me").json()["primary_grant_id"] is None


# Invitation links


def test_the_invitation_link_keeps_the_token_out_of_the_request_path() -> None:
    link = invitation_link("abc_DEF-123")
    path, _, fragment = link.partition("#")
    assert path == "/invite"
    assert fragment == "token=abc_DEF-123"


# The CSRF check relies on Origin


def _secure_csrf_client() -> tuple[Client, str]:
    client = Client(enforce_csrf_checks=True)
    token = get_token(RequestFactory().get("/"))
    client.cookies["csrftoken"] = token
    return client, token


def _login(client: Client, token: str, **headers: str) -> Any:
    return client.post(
        "/api/v1/auth/login",
        data={"email": "nobody@app.invalid", "password": "x" * 16},
        content_type="application/json",
        secure=True,
        headers={"X-CSRFToken": token, **headers},
    )


def test_a_same_origin_request_without_a_referer_passes_the_csrf_check() -> None:
    client, token = _secure_csrf_client()
    response = _login(client, token, Origin="https://testserver")
    assert response.status_code != 403 or response.json()["error"]["code"] != "csrf_failed"


@pytest.mark.parametrize("headers", [{"Origin": "https://evil.example"}, {}])
def test_a_foreign_or_missing_origin_fails_the_csrf_check(headers: dict[str, str]) -> None:
    client, token = _secure_csrf_client()
    response = _login(client, token, **headers)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "csrf_failed"


def test_responses_ask_browsers_to_send_no_referer() -> None:
    assert Client().get("/health/live").headers["Referrer-Policy"] == "no-referrer"

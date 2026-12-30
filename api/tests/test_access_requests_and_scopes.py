"""Access requests, retreat grants naming their event, the primary grant, invitation links and the
Origin-based CSRF check."""

from __future__ import annotations

import re
import uuid
from collections.abc import Callable
from datetime import timedelta
from typing import Any
from urllib.parse import urlsplit

import pytest
from allauth.account.models import EmailAddress
from django.core import mail
from django.db import IntegrityError, transaction
from django.db.models import F
from django.middleware.csrf import get_token
from django.test import Client, RequestFactory
from django.utils import timezone

from apps.identity.api.views.access_requests import ACCESS_REQUESTS_PER_HOUR
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AccessRequest, AppUser, RoleGrant, ScopeNode
from apps.identity.services.bootstrap import bootstrap_admin, without_an_approver
from apps.identity.services.grants import GrantRequest, grant_role, revoke_role_grant
from apps.identity.services.invitations import invitation_link
from apps.identity.services.scopes import hold_scope, register_record_scope, rename_record_scope
from apps.platform.domain.errors import AuthRequiredError, ConflictError, NotFoundError, ValidationError
from apps.platform.models import AuditEvent, OutboxMessage, RestoreTombstone
from apps.platform.services.crypto import KeyRing, unseal
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.conftest import GOOD_PASSWORD, grant, post, register_scope, sign_in
from tests.people import graduate_scope, new_account, new_beneficiary, new_school

pytestmark = pytest.mark.django_db
MakeUser = Callable[..., AppUser]

ACCESS = {
    "kind": "access",
    "reason": "I coordinate the Nakuru retreat this term.",
    "path": "/events/42",
    "refusal": "Your access does not cover this record. If you need it, ask an access administrator.",
}


def _error(response: Any) -> dict[str, Any]:
    error: dict[str, Any] = response.json()["error"]
    return error


def _submit(client: Client, **changes: Any) -> Any:
    return post(client, "/api/v1/access-requests", {**ACCESS, **changes})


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
    for role in (Role.LEADERSHIP_COORDINATOR, Role.TECHNICAL_OPERATOR):
        viewer = sign_in(make_user(role))
        assert viewer.get("/api/v1/access-requests").status_code == 403
        assert post(viewer, f"/api/v1/access-requests/{request_id}/resolve", {"note": "ok then"}).status_code == 403
    stale = sign_in(make_user(Role.ACCESS_ADMINISTRATOR), step_up=False)
    refused = post(stale, f"/api/v1/access-requests/{request_id}/resolve", {"note": "ok then"})
    assert _error(refused)["code"] == "step_up_required"
    without_access = sign_in(make_user()).get("/api/v1/access-requests")
    assert (without_access.status_code, _error(without_access)["code"]) == (400, "active_compartment_required")


@pytest.mark.parametrize(
    "changes",
    [
        {"reason": "too short"},
        {"path": "//evil.example/x"},
        {"path": "https://evil.example"},
        {"path": "/\\evil.example/x"},
        {"path": "/\t/evil.example"},
        {"path": "/events/1\nX"},
        {"reason": "Please approve\u202e this request"},
        {"refusal": "Approved\u200b by an administrator"},
        {"kind": "promotion"},
        {"requester_id": str(uuid.uuid4())},
    ],
)
def test_malformed_requests_are_refused(make_user: MakeUser, changes: dict[str, str]) -> None:
    response = _submit(sign_in(make_user(), step_up=False), **changes)
    assert response.status_code == 400
    assert _error(response)["code"] == "validation_failed"


def test_one_open_request_per_page_and_a_limit_that_counts_refusals(make_user: MakeUser) -> None:
    client = sign_in(make_user(), step_up=False)
    assert _submit(client).status_code == 201
    assert _submit(client).status_code == 409
    for index in range(ACCESS_REQUESTS_PER_HOUR - 2):
        assert _submit(client, path=f"/events/{index}").status_code == 201
    limited = _submit(client, path="/events/last")
    assert limited.status_code == 429
    assert limited.headers["Retry-After"] == "3600"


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


def test_requesters_see_only_their_own_requests(make_user: MakeUser) -> None:
    mine = sign_in(make_user(), step_up=False)
    request_id = _submit(mine).json()["id"]
    _submit(sign_in(make_user(), step_up=False))
    assert [item["id"] for item in mine.get("/api/v1/me/access-requests").json()["items"]] == [request_id]


def test_a_decision_must_resolve_or_decline(make_user: MakeUser) -> None:
    admin = make_user(Role.ACCESS_ADMINISTRATOR)
    with rls_transaction(SYSTEM_CONTEXT):
        item = AccessRequest.objects.create(requester=make_user(), kind="access", reason="x" * 10, path="/x")
    with pytest.raises(ValueError, match="resolves or declines"):
        item.decide(admin, AccessRequest.Status.SUBMITTED, "note", timezone.now())


@pytest.fixture
def nakuru() -> ScopeNode:
    return register_scope(ScopeType.EVENT, "Nakuru 2027")


@pytest.fixture
def day_two(nakuru: ScopeNode) -> ScopeNode:
    return register_scope(ScopeType.RETREAT_DAY, "Day 2", nakuru)


def _retreat_grant(user: AppUser, scope: ScopeNode, **changes: Any) -> dict[str, Any]:
    return {
        "user_id": str(user.pk),
        "role": "Retreat coordinator",
        "scope_type": scope.kind,
        "scope_id": str(scope.pk),
        "reason": "Leading the second retreat day",
        **changes,
    }


def test_a_retreat_grant_takes_its_event_from_the_registry(
    make_user: MakeUser, nakuru: ScopeNode, day_two: ScopeNode
) -> None:
    admin = sign_in(make_user(Role.SYSTEM_ADMIN))
    target = make_user()
    created = post(admin, "/api/v1/grants", _retreat_grant(target, day_two, scope_ref="A misleading label"))
    assert created.status_code == 201
    body = created.json()
    assert (body["parent_event_id"], body["parent_event_ref"], body["scope_ref"]) == (
        str(nakuru.pk),
        "Nakuru 2027",
        "Day 2",
    )
    me = sign_in(target, step_up=False).get("/api/v1/me").json()
    assert me["grants"][0]["parent_event_id"] == str(nakuru.pk)


@pytest.mark.parametrize(
    "changes",
    [
        {"scope_id": None, "scope_ref": "Day 2"},
        {"scope_id": str(uuid.uuid4())},
        {"scope_type": "RETREAT_SESSION"},
        {"parent_event_ref": "Nakuru 2027"},
    ],
)
def test_a_retreat_grant_must_point_at_a_registered_retreat(
    make_user: MakeUser, day_two: ScopeNode, changes: dict[str, Any]
) -> None:
    admin = sign_in(make_user(Role.SYSTEM_ADMIN))
    response = post(admin, "/api/v1/grants", _retreat_grant(make_user(), day_two, **changes))
    assert response.status_code == 400


def test_an_organization_grant_cannot_carry_a_scope_id(make_user: MakeUser, nakuru: ScopeNode) -> None:
    admin = sign_in(make_user(Role.SYSTEM_ADMIN))
    response = post(
        admin,
        "/api/v1/grants",
        {
            "user_id": str(make_user().pk),
            "role": "Records steward",
            "scope_type": "ORGANIZATION",
            "scope_id": str(nakuru.pk),
            "reason": "Joining the records team",
        },
    )
    assert response.status_code == 400


def test_an_event_administrator_covers_only_their_own_retreats(
    make_user: MakeUser, nakuru: ScopeNode, day_two: ScopeNode
) -> None:
    other_day = register_scope(ScopeType.RETREAT_DAY, "Day 1", register_scope(ScopeType.EVENT, "Mombasa 2027"))
    scoped = make_user()
    grant(scoped, Role.ACCESS_ADMINISTRATOR, ScopeType.EVENT, scope_id=nakuru.pk, include_descendants=True)
    client = sign_in(scoped)
    assert post(client, "/api/v1/grants", _retreat_grant(make_user(), day_two)).status_code == 201
    refused = post(client, "/api/v1/grants", _retreat_grant(make_user(), other_day))
    assert refused.status_code == 403
    by_label = make_user()
    grant(by_label, Role.ACCESS_ADMINISTRATOR, ScopeType.EVENT, scope_ref="Nakuru 2027", include_descendants=True)
    assert post(sign_in(by_label), "/api/v1/grants", _retreat_grant(make_user(), day_two)).status_code == 403


def test_an_event_administrator_gives_a_role_without_searching_every_account(
    make_user: MakeUser, nakuru: ScopeNode, day_two: ScopeNode
) -> None:
    scoped, person = make_user(), new_account("Zuri Example")
    grant(scoped, Role.ACCESS_ADMINISTRATOR, ScopeType.EVENT, scope_id=nakuru.pk, include_descendants=True)
    client = sign_in(scoped)
    refused = client.get("/api/v1/accounts", {"search": "Zuri"})
    assert refused.status_code == 403
    assert "Zuri" not in refused.content.decode()
    assert post(client, "/api/v1/grants", _retreat_grant(person, day_two)).status_code == 201


def test_a_label_naming_a_registered_scope_means_that_scope(make_user: MakeUser, nakuru: ScopeNode) -> None:
    admin = sign_in(make_user(Role.SYSTEM_ADMIN))
    target = make_user()
    base = {"user_id": str(target.pk), "role": "Event coordinator", "scope_type": "EVENT", "reason": "Coordinating"}
    by_label = post(admin, "/api/v1/grants", base | {"scope_ref": "  nakuru   2027 "})
    assert by_label.status_code == 201
    assert (by_label.json()["scope_id"], by_label.json()["scope_ref"]) == (str(nakuru.pk), "Nakuru 2027")
    assert post(admin, "/api/v1/grants", base | {"scope_id": str(nakuru.pk)}).status_code == 409


def test_registering_a_retreat_needs_authority_over_child_activities(make_user: MakeUser, nakuru: ScopeNode) -> None:
    scoped = make_user()
    grant(scoped, Role.ACCESS_ADMINISTRATOR, ScopeType.EVENT, scope_id=nakuru.pk)
    body = {"kind": "RETREAT_DAY", "name": "Day 9", "parent_id": str(nakuru.pk)}
    assert post(sign_in(scoped), "/api/v1/scopes", body).status_code == 403


@pytest.mark.parametrize("name", ["Kenya\u200bRetreat", "Kenya\u202eRetreat"])
def test_scope_names_refuse_hidden_characters(make_user: MakeUser, name: str) -> None:
    response = post(sign_in(make_user(Role.SYSTEM_ADMIN)), "/api/v1/scopes", {"kind": "EVENT", "name": name})
    assert response.status_code == 400


def test_scope_names_are_normalized_before_the_uniqueness_check(make_user: MakeUser, nakuru: ScopeNode) -> None:
    admin = sign_in(make_user(Role.SYSTEM_ADMIN))
    assert post(admin, "/api/v1/scopes", {"kind": "EVENT", "name": "Nakuru   2027"}).status_code == 409
    assert (
        post(
            admin, "/api/v1/scopes", {"kind": "EVENT", "name": "\uff2e\uff41\uff4b\uff55\uff52\uff55 2027"}
        ).status_code
        == 409
    )


def test_a_scoped_administrator_lists_only_the_scopes_they_cover(
    make_user: MakeUser, nakuru: ScopeNode, day_two: ScopeNode
) -> None:
    mombasa = register_scope(ScopeType.EVENT, "Mombasa 2027")
    register_scope(ScopeType.RETREAT_DAY, "Day 1", mombasa)
    scoped = make_user()
    grant(scoped, Role.ACCESS_ADMINISTRATOR, ScopeType.EVENT, scope_id=nakuru.pk, include_descendants=True)
    names = [item["name"] for item in sign_in(scoped).get("/api/v1/scopes").json()["items"]]
    assert names == ["Nakuru 2027", "Day 2"]
    narrow = make_user()
    grant(narrow, Role.ACCESS_ADMINISTRATOR, ScopeType.EVENT, scope_id=nakuru.pk)
    assert [i["name"] for i in sign_in(narrow).get("/api/v1/scopes").json()["items"]] == ["Nakuru 2027"]
    everyone = [i["name"] for i in sign_in(make_user(Role.SYSTEM_ADMIN)).get("/api/v1/scopes").json()["items"]]
    assert len(everyone) == 4


def test_a_label_only_administrator_with_nothing_registered_cannot_list(make_user: MakeUser) -> None:
    scoped = make_user()
    grant(scoped, Role.ACCESS_ADMINISTRATOR, ScopeType.EVENT, scope_ref="Somewhere")
    assert sign_in(scoped).get("/api/v1/scopes").status_code == 403


def _register_event(admin: Client, name: str) -> str:
    created = post(admin, "/api/v1/scopes", {"kind": "EVENT", "name": name})
    assert created.status_code == 201, created.json()
    return str(created.json()["id"])


def _spelled_apart(grant_: RoleGrant) -> None:
    """Give the row a key out of step with its label, the only way two active copies can coexist."""
    with rls_transaction(SYSTEM_CONTEXT):
        RoleGrant.objects.filter(pk=grant_.pk).update(scope_key=f"stale {grant_.pk}")


def test_registering_a_scope_links_access_given_by_its_label(make_user: MakeUser) -> None:
    holder = make_user()
    held = grant(holder, Role.ACCESS_ADMINISTRATOR, ScopeType.EVENT, scope_ref="nakuru  2027", include_descendants=True)
    other = grant(make_user(), Role.EVENT_COORDINATOR, ScopeType.EVENT, scope_ref="Mombasa 2027")
    admin = sign_in(make_user(Role.SYSTEM_ADMIN))
    event_id = _register_event(admin, "Nakuru 2027")
    with rls_transaction(SYSTEM_CONTEXT):
        held.refresh_from_db()
        other.refresh_from_db()
    assert (str(held.scope_id), held.scope_ref, held.scope_key, held.revoked_at) == (event_id, "Nakuru 2027", "", None)
    assert (other.scope_id, other.scope_key) == (None, "mombasa 2027")
    body = {"kind": "RETREAT_DAY", "name": "Day 1", "parent_id": event_id}
    assert post(sign_in(holder), "/api/v1/scopes", body).status_code == 201


def test_linking_merges_copies_of_one_grant_into_the_strongest(make_user: MakeUser) -> None:
    holder = make_user()
    now = timezone.now()
    first = grant(
        holder,
        Role.EVENT_COORDINATOR,
        ScopeType.EVENT,
        scope_ref="Nakuru 2027",
        valid_from=now - timedelta(days=2),
        valid_until=now + timedelta(days=1),
    )
    _spelled_apart(first)
    second = grant(
        holder,
        Role.EVENT_COORDINATOR,
        ScopeType.EVENT,
        scope_ref="Nakuru 2027",
        valid_from=now - timedelta(days=1),
        include_descendants=True,
        sensitivity_tier="restricted",
        has_safeguarding_grant=True,
    )
    _register_event(sign_in(make_user(Role.SYSTEM_ADMIN)), "NAKURU 2027")
    with rls_transaction(SYSTEM_CONTEXT):
        first.refresh_from_db()
        second.refresh_from_db()
        event = AuditEvent.objects.get(action="scope.register")
        assert RestoreTombstone.objects.filter(control_type="grant_revoked", target_id=first.pk).exists()
    # Clearance is never added to a grant, so the one that has it is the one kept.
    assert second.revoked_at is None
    assert (second.include_descendants, second.sensitivity_tier, second.has_safeguarding_grant, second.valid_until) == (
        True,
        "restricted",
        True,
        None,
    )
    assert first.revoked_at is not None
    assert event.metadata["merged_grants"] == [
        {"grant_id": str(first.pk), "merged_into": str(second.pk), "user_id": str(holder.pk)}
    ]
    holder.refresh_from_db()
    assert holder.authorization_revision == 2


def test_an_expired_grant_never_replaces_a_live_one_when_linking(make_user: MakeUser) -> None:
    holder = make_user()
    now = timezone.now()
    expired = grant(
        holder,
        Role.EVENT_COORDINATOR,
        ScopeType.EVENT,
        scope_ref="Nakuru 2027",
        valid_from=now - timedelta(days=9),
        valid_until=now - timedelta(days=1),
        has_safeguarding_grant=True,
    )
    _spelled_apart(expired)
    live = grant(holder, Role.EVENT_COORDINATOR, ScopeType.EVENT, scope_ref="Nakuru 2027")
    event_id = _register_event(sign_in(make_user(Role.SYSTEM_ADMIN)), "Nakuru 2027")
    with rls_transaction(SYSTEM_CONTEXT):
        expired.refresh_from_db()
        live.refresh_from_db()
    assert (expired.revocation_reason, expired.scope_id) == ("Expired.", None)
    assert (str(live.scope_id), live.revoked_at, live.has_safeguarding_grant) == (event_id, None, False)
    holder.refresh_from_db()
    assert holder.authorization_revision == 1


def test_a_grant_scheduled_ahead_stays_a_grant_of_its_own_when_linked(make_user: MakeUser) -> None:
    holder = make_user()
    now = timezone.now()
    live = grant(holder, Role.EVENT_COORDINATOR, ScopeType.EVENT, scope_ref="Nakuru 2027")
    _spelled_apart(live)
    ahead: dict[str, Any] = {"scope_ref": "Nakuru 2027", "valid_from": now + timedelta(days=30)}
    renewal = grant(holder, Role.EVENT_COORDINATOR, ScopeType.EVENT, has_safeguarding_grant=True, **ahead)
    _spelled_apart(renewal)
    copy = grant(holder, Role.EVENT_COORDINATOR, ScopeType.EVENT, sensitivity_tier="restricted", **ahead)
    event_id = _register_event(sign_in(make_user(Role.SYSTEM_ADMIN)), "Nakuru 2027")
    with rls_transaction(SYSTEM_CONTEXT):
        for row in (live, renewal, copy):
            row.refresh_from_db()
        assert not RestoreTombstone.objects.filter(target_id=renewal.pk).exists()
    assert (str(live.scope_id), live.revoked_at, live.has_safeguarding_grant) == (event_id, None, False)
    assert (str(renewal.scope_id), renewal.revoked_at, renewal.valid_from) == (event_id, None, ahead["valid_from"])
    assert (renewal.has_safeguarding_grant, renewal.sensitivity_tier) == (True, "restricted")
    assert copy.revoked_at is not None


def test_a_scheduled_grant_in_force_still_blocks_a_second_one(make_user: MakeUser) -> None:
    holder, now = make_user(), timezone.now()
    school: dict[str, Any] = {"scope_type": ScopeType.SCHOOL, "scope_ref": "Hill School"}
    started: dict[str, Any] = {"created_at": now - timedelta(days=9), "valid_from": now - timedelta(days=1)}
    grant(holder, Role.RECORDS_STEWARD, **school, **started)
    request = GrantRequest(user_id=holder.pk, role=Role.RECORDS_STEWARD, reason="Again", **school)
    with pytest.raises(ConflictError):
        grant_role(make_user(Role.SYSTEM_ADMIN), request)
    with pytest.raises(IntegrityError), transaction.atomic():
        grant(holder, Role.RECORDS_STEWARD, **school, **started)


def test_one_active_grant_per_label_however_it_is_spelled(make_user: MakeUser) -> None:
    holder = make_user()
    grant(holder, Role.EVENT_COORDINATOR, ScopeType.EVENT, scope_ref="Strasse 2027")
    with pytest.raises(IntegrityError), transaction.atomic():
        grant(holder, Role.EVENT_COORDINATOR, ScopeType.EVENT, scope_ref=" STRA\u00dfE  2027 ")


def test_every_event_or_school_grant_names_its_scope(make_user: MakeUser) -> None:
    admin = sign_in(make_user(Role.SYSTEM_ADMIN))
    base = {
        "user_id": str(make_user().pk),
        "role": "Event coordinator",
        "scope_type": "EVENT",
        "reason": "Coordinating",
    }
    assert post(admin, "/api/v1/grants", base | {"scope_ref": "  "}).status_code == 400
    with pytest.raises(IntegrityError), transaction.atomic():
        grant(make_user(), Role.EVENT_COORDINATOR, ScopeType.EVENT)


def test_registering_a_scope_links_open_invitations_by_label(make_user: MakeUser) -> None:
    admin = sign_in(make_user(Role.SYSTEM_ADMIN))
    invited = post(
        admin,
        "/api/v1/invitations",
        {
            "email": "late@example.invalid",
            "intended_role": "Event coordinator",
            "scope_type": "EVENT",
            "scope_ref": "Kisumu 2028",
            "reason": "Joining the Kisumu team",
        },
    ).json()
    event_id = post(admin, "/api/v1/scopes", {"kind": "EVENT", "name": "kisumu 2028"}).json()["id"]
    listed = admin.get("/api/v1/invitations").json()["items"]
    assert [(i["id"], i["scope_id"]) for i in listed] == [(invited["id"], event_id)]


def test_the_database_requires_a_registered_scope_on_retreat_grants(make_user: MakeUser) -> None:
    holder = make_user()
    with pytest.raises(IntegrityError), rls_transaction(SYSTEM_CONTEXT), without_an_approver(), transaction.atomic():
        RoleGrant.objects.create(
            user=holder, role=Role.RETREAT_COORDINATOR.value, scope_type=ScopeType.RETREAT_SESSION.value
        )


def test_a_retreat_invitation_carries_its_registered_scope_to_the_grant(make_user: MakeUser, nakuru: ScopeNode) -> None:
    session = register_scope(ScopeType.RETREAT_SESSION, "Session 3", nakuru)
    admin = sign_in(make_user(Role.SYSTEM_ADMIN))
    issued = post(
        admin,
        "/api/v1/invitations",
        {
            "email": "facilitator@example.invalid",
            "intended_role": "Selected graduate facilitator",
            "scope_type": "RETREAT_SESSION",
            "scope_id": str(session.pk),
            "reason": "Facilitating one session",
        },
    )
    assert issued.status_code == 201
    assert issued.json()["parent_event_ref"] == "Nakuru 2027"
    message = OutboxMessage.objects.get(event_type="identity.invitation_issued")
    token = unseal(message.payload["sealed_token"], KeyRing.OUTBOX)
    accepted = Client().post(
        "/api/v1/invitations/accept", {"token": token, "password": GOOD_PASSWORD}, content_type="application/json"
    )
    assert accepted.status_code == 201
    with rls_transaction(SYSTEM_CONTEXT):
        created = RoleGrant.objects.get(user_id=accepted.json()["user_id"])
    assert (created.scope_type, created.scope_id) == ("RETREAT_SESSION", session.pk)


def test_administrators_register_and_list_scopes(make_user: MakeUser) -> None:
    admin = sign_in(make_user(Role.SYSTEM_ADMIN))
    event = post(admin, "/api/v1/scopes", {"kind": "EVENT", "name": "Nakuru 2027"})
    assert event.status_code == 201
    event_id = event.json()["id"]
    day = post(admin, "/api/v1/scopes", {"kind": "RETREAT_DAY", "name": "Day 1", "parent_id": event_id})
    assert day.status_code == 201
    assert day.json()["parent_name"] == "Nakuru 2027"
    assert post(admin, "/api/v1/scopes", {"kind": "EVENT", "name": "nakuru 2027"}).status_code == 409
    listed = admin.get(f"/api/v1/scopes?parent_id={event_id}").json()["items"]
    assert [item["name"] for item in listed] == ["Day 1"]


@pytest.mark.parametrize(
    "body",
    [
        {"kind": "RETREAT_DAY", "name": "Orphan day"},
        {"kind": "ORGANIZATION", "name": "Everything"},
        {"kind": "SCHOOL", "name": "   "},
    ],
)
def test_malformed_scopes_are_refused(make_user: MakeUser, body: dict[str, str]) -> None:
    assert post(sign_in(make_user(Role.SYSTEM_ADMIN)), "/api/v1/scopes", body).status_code == 400


def test_a_retreat_cannot_hang_under_another_retreat(make_user: MakeUser, day_two: ScopeNode) -> None:
    admin = sign_in(make_user(Role.SYSTEM_ADMIN))
    body = {"kind": "RETREAT_SESSION", "name": "Session 1", "parent_id": str(day_two.pk)}
    assert post(admin, "/api/v1/scopes", body).status_code == 400


def test_registering_scopes_needs_authority_over_the_parent(make_user: MakeUser, nakuru: ScopeNode) -> None:
    scoped = make_user()
    grant(scoped, Role.ACCESS_ADMINISTRATOR, ScopeType.EVENT, scope_id=nakuru.pk, include_descendants=True)
    client = sign_in(scoped)
    own = {"kind": "RETREAT_DAY", "name": "Day 3", "parent_id": str(nakuru.pk)}
    assert post(client, "/api/v1/scopes", own).status_code == 201
    assert post(client, "/api/v1/scopes", {"kind": "EVENT", "name": "Elsewhere"}).status_code == 403
    editor = sign_in(make_user(Role.CONTENT_EDITOR))
    assert post(editor, "/api/v1/scopes", own | {"name": "Day 4"}).status_code == 403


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


def test_a_grant_that_starts_later_never_displaces_the_primary(make_user: MakeUser) -> None:
    user = make_user()
    now = timezone.now()
    grant(user, Role.RECORDS_STEWARD, created_at=now - timedelta(days=3), valid_from=now - timedelta(hours=1))
    started_first = grant(
        user,
        Role.GRADUATE,
        ScopeType.SCHOOL,
        scope_ref="Alliance High",
        created_at=now - timedelta(days=1),
        valid_from=now - timedelta(days=2),
    )
    assert sign_in(user, step_up=False).get("/api/v1/me").json()["primary_grant_id"] == str(started_first.pk)


def test_grants_made_at_the_same_moment_have_a_fixed_order(make_user: MakeUser) -> None:
    user = make_user()
    moment = timezone.now() - timedelta(minutes=1)
    ids = sorted(
        str(grant(user, role, ScopeType.EVENT, scope_ref="Nakuru 2027", created_at=moment, valid_from=moment).pk)
        for role in (Role.EVENT_COORDINATOR, Role.RETREAT_COORDINATOR, Role.MISSION_COORDINATOR)
    )
    body = sign_in(user, step_up=False).get("/api/v1/me").json()
    assert [g["id"] for g in body["grants"]] == ids
    assert body["primary_grant_id"] == ids[0]


def test_an_account_with_no_live_grant_has_no_primary(make_user: MakeUser) -> None:
    assert sign_in(make_user(), step_up=False).get("/api/v1/me").json()["primary_grant_id"] is None


def test_the_invitation_link_keeps_the_token_out_of_the_request_path() -> None:
    link = invitation_link("https://benems.example/", "abc_DEF-123")
    parts = urlsplit(link)
    assert (parts.scheme, parts.netloc, parts.path) == ("https", "benems.example", "/invite")
    assert parts.fragment == "token=abc_DEF-123"


def test_password_reset_emails_keep_the_key_out_of_the_request_path(
    make_user: MakeUser, django_capture_on_commit_callbacks: Any
) -> None:
    user = make_user(email="reset@example.invalid")
    with rls_transaction(SYSTEM_CONTEXT):
        EmailAddress.objects.create(user=user, email=user.email, verified=True, primary=True)
    with django_capture_on_commit_callbacks(execute=True):
        response = Client().post(
            "/api/v1/auth/password/request", {"email": user.email}, content_type="application/json"
        )
    assert response.status_code == 200
    message = mail.outbox[-1]
    assert message.subject == "Choose a new password for KenyaHELP BeneMS"
    assert "for 30 minutes" in str(message.body)
    assert "example.com" not in f"{message.subject} {message.body}"
    links = re.findall(r"https?://\S+", str(message.body))
    reset_links = [link for link in links if "/account/password/reset" in link]
    assert reset_links
    assert all(
        urlsplit(link).path == "/account/password/reset" and "key=" in urlsplit(link).fragment for link in reset_links
    )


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


def test_other_sites_are_sent_no_referer() -> None:
    assert Client().get("/health/live").headers["Referrer-Policy"] == "same-origin"


def test_a_record_scope_is_registered_without_its_own_audit_event(make_user: MakeUser) -> None:
    holder = make_user()
    labelled = grant(holder, Role.EVENT_COORDINATOR, ScopeType.EVENT, scope_ref="Eldoret 2028")
    events_before = AuditEvent.objects.count()
    with rls_transaction(SYSTEM_CONTEXT):
        node = register_record_scope(ScopeType.EVENT, " Eldoret   2028 ", created_by=None, now=timezone.now())
        labelled.refresh_from_db()
        day = register_record_scope(
            ScopeType.RETREAT_DAY, "Day 1", parent_id=node.pk, created_by=None, now=timezone.now()
        )
    assert node.name == "Eldoret 2028"
    assert labelled.scope_id == node.pk
    assert node.linked_access.as_metadata() == {"linked": 1, "expired_grants": [], "merged_grants": []}
    assert day.parent_id == node.pk
    assert AuditEvent.objects.count() == events_before
    with pytest.raises(ConflictError), rls_transaction(SYSTEM_CONTEXT):
        register_record_scope(ScopeType.EVENT, "eldoret 2028", created_by=None, now=timezone.now())


def test_renaming_a_record_scope_keeps_live_labels_in_step(make_user: MakeUser, nakuru: ScopeNode) -> None:
    live = grant(make_user(), Role.EVENT_COORDINATOR, ScopeType.EVENT, scope_id=nakuru.pk, scope_ref=nakuru.name)
    ended = grant(
        make_user(),
        Role.EVENT_COORDINATOR,
        ScopeType.EVENT,
        scope_id=nakuru.pk,
        scope_ref=nakuru.name,
        revoked_at=timezone.now(),
    )
    register_scope(ScopeType.EVENT, "Mombasa 2027")
    with rls_transaction(SYSTEM_CONTEXT):
        renamed = rename_record_scope(nakuru.pk, "Nakuru  Summit 2027")
        live.refresh_from_db()
        ended.refresh_from_db()
    assert renamed.name == live.scope_ref == "Nakuru Summit 2027"
    assert ended.scope_ref == "Nakuru 2027"
    with pytest.raises(ConflictError), rls_transaction(SYSTEM_CONTEXT):
        rename_record_scope(nakuru.pk, "mombasa 2027")
    for bad in ("", "x" * 129, "Nakuru\u200b"):
        with pytest.raises(ValidationError), rls_transaction(SYSTEM_CONTEXT):
            rename_record_scope(nakuru.pk, bad)
    with pytest.raises(NotFoundError), rls_transaction(SYSTEM_CONTEXT):
        rename_record_scope(uuid.uuid4(), "Anything")


def test_a_record_scope_is_refused_to_someone_whose_access_changed_since(
    make_user: MakeUser, nakuru: ScopeNode
) -> None:
    actor, now = make_user(Role.EVENT_COORDINATOR), timezone.now()
    with rls_transaction(SYSTEM_CONTEXT):
        assert register_record_scope(ScopeType.EVENT, "Meru 2027", created_by=actor, actor=actor, now=now)
    with rls_transaction(SYSTEM_CONTEXT):
        assert rename_record_scope(nakuru.pk, "Nakuru Outreach", actor=actor).name == "Nakuru Outreach"
        AppUser.objects.filter(pk=actor.pk).update(authorization_revision=F("authorization_revision") + 1)
    with pytest.raises(AuthRequiredError), rls_transaction(SYSTEM_CONTEXT):
        register_record_scope(ScopeType.EVENT, "Embu 2027", created_by=actor, actor=actor, now=now)
    with pytest.raises(AuthRequiredError), rls_transaction(SYSTEM_CONTEXT):
        rename_record_scope(nakuru.pk, "Nakuru again", actor=actor)
    with rls_transaction(SYSTEM_CONTEXT):
        assert not ScopeNode.objects.filter(name__in=["Embu 2027", "Nakuru again"]).exists()


def test_a_scope_below_another_is_registered_while_later_locks_are_held(nakuru: ScopeNode) -> None:
    with rls_transaction(SYSTEM_CONTEXT):
        hold_scope(nakuru.pk)
        day = register_record_scope(
            ScopeType.RETREAT_DAY, "Day 1", parent_id=nakuru.pk, created_by=None, now=timezone.now()
        )
    assert day.parent_id == nakuru.pk


def test_renaming_a_scope_links_access_given_by_its_new_name(make_user: MakeUser) -> None:
    holder = make_user()
    with rls_transaction(SYSTEM_CONTEXT), without_an_approver():
        node = register_record_scope(ScopeType.EVENT, "Nakuru", created_by=None, now=timezone.now())
        fields = {"user": holder, "role": Role.RECORDS_STEWARD, "scope_type": ScopeType.EVENT}
        by_id = RoleGrant.objects.create(**fields, scope_id=node.pk, scope_ref="Nakuru")
        by_name = RoleGrant.objects.create(**fields, scope_ref="Mombasa", include_descendants=True)
    with rls_transaction(SYSTEM_CONTEXT):
        renamed = rename_record_scope(node.pk, "MOMBASA")
    by_id.refresh_from_db()
    by_name.refresh_from_db()
    assert (by_id.scope_ref, by_id.include_descendants, by_id.revoked_at) == ("MOMBASA", True, None)
    assert by_name.revoked_at is not None
    assert renamed.linked_access.linked == 1


def test_an_old_label_that_todays_rules_refuse_can_still_be_withdrawn(make_user: MakeUser) -> None:
    holder = make_user()
    with rls_transaction(SYSTEM_CONTEXT), without_an_approver():
        held = RoleGrant.objects.create(
            user=holder, role=Role.RECORDS_STEWARD, scope_type=ScopeType.SCHOOL, scope_ref="Moi\u200d Girls"
        )
    revoke_role_grant(make_user(Role.SYSTEM_ADMIN), held.pk, "Left")
    held.refresh_from_db()
    assert held.revoked_at is not None


def test_an_administrator_whose_grant_lapsed_can_be_bootstrapped_again() -> None:
    now = timezone.now()
    admin = bootstrap_admin("root@example.invalid", GOOD_PASSWORD, now=now - timedelta(days=2)).user
    RoleGrant.objects.filter(user=admin).update(valid_until=now - timedelta(days=1))
    assert bootstrap_admin("root@example.invalid", None, now=now).created_grant
    assert RoleGrant.objects.filter(user=admin, revoked_at__isnull=True, valid_until__isnull=True).count() == 1


def test_graduate_access_must_point_at_a_registered_graduate(make_user: MakeUser) -> None:
    admin, target = sign_in(make_user(Role.SYSTEM_ADMIN)), make_user()
    record = new_beneficiary(new_school(), "Amina Wanjiru")
    graduate = graduate_scope(record)
    body = {
        "user_id": str(target.pk),
        "role": Role.GRADUATE.value,
        "scope_type": "GRADUATE",
        "scope_ref": record.kh_code,
        "reason": "Opening their own portal",
    }
    refused = post(admin, "/api/v1/grants", body)
    assert refused.status_code == 400
    assert "registered scope" in refused.json()["error"]["message"]
    created = post(admin, "/api/v1/grants", body | {"scope_id": str(graduate.pk)})
    assert created.status_code == 201, created.content
    with pytest.raises(IntegrityError), transaction.atomic():
        grant(target, Role.GRADUATE, ScopeType.GRADUATE, scope_ref=record.kh_code)


def test_graduates_are_listed_only_for_people_who_work_with_them(make_user: MakeUser) -> None:
    graduate_scope(new_beneficiary(new_school()))
    register_scope(ScopeType.EVENT, "Nakuru 2027")

    def kinds(role: Role) -> set[str]:
        return {row["kind"] for row in sign_in(make_user(role)).get("/api/v1/scopes").json()["items"]}

    assert "GRADUATE" in kinds(Role.ACCESS_ADMINISTRATOR)
    assert kinds(Role.TECHNICAL_OPERATOR) == {"SCHOOL", "EVENT"}


def test_a_graduates_scope_takes_the_id_and_the_code_of_their_record(make_user: MakeUser) -> None:
    client = sign_in(make_user(Role.SYSTEM_ADMIN))
    record = new_beneficiary(new_school(), "Amina Wanjiru")
    archived = new_beneficiary(new_school(), archived_at=timezone.now(), archive_reason="Left")
    for unknown in ("Amina Wanjiru", "NOBODY-1", archived.kh_code):
        refused = post(client, "/api/v1/scopes", {"kind": "GRADUATE", "name": unknown})
        assert refused.status_code == 400, refused.content
        assert "code" in refused.json()["error"]["message"]
    created = post(client, "/api/v1/scopes", {"kind": "GRADUATE", "name": record.kh_code.lower()})
    assert created.status_code == 201, created.content
    with rls_transaction(SYSTEM_CONTEXT):
        node = ScopeNode.objects.get(kind="GRADUATE")
    assert (node.pk, node.name) == (record.pk, record.kh_code)
    assert post(client, "/api/v1/scopes", {"kind": "GRADUATE", "name": record.kh_code}).status_code == 409


def test_who_may_not_register_scopes_learns_no_beneficiary_codes(make_user: MakeUser) -> None:
    record = new_beneficiary(new_school())
    client = sign_in(make_user(Role.SCHOLARSHIP_COORDINATOR))
    answers = [post(client, "/api/v1/scopes", {"kind": "GRADUATE", "name": n}) for n in (record.kh_code, "NOBODY-1")]
    assert [answer.status_code for answer in answers] == [403, 403]

from __future__ import annotations

import io
import json
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from allauth.mfa.models import Authenticator
from django.core import mail
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client
from django.utils import timezone

from apps.identity.api.views.invitations import ACCEPT_LIMIT_PER_HOUR
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser, Invitation, MfaRecoveryRequest, RoleGrant, UserSession
from apps.identity.services.grants import disable_user, revoke_role_grant
from apps.identity.services.restore import replay_restore_controls
from apps.platform.domain.errors import PermissionDeniedError
from apps.platform.models import AuditEvent, IdempotencyRecord, OutboxMessage, RestoreTombstone
from apps.platform.services.crypto import KeyRing, unseal
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.conftest import (
    GOOD_PASSWORD,
    appoint_to_safeguarding,
    grant,
    post,
    record_mfa,
    register_scope,
    restored_from_backup,
    sign_in,
)

pytestmark = pytest.mark.django_db
MakeUser = Callable[..., AppUser]
COMMON_WORD = "password1234"
TOO_SHORT = "Zq9x"

INVITE = {
    "email": "Newcomer@Example.invalid",
    "intended_role": "Records steward",
    "scope_type": "ORGANIZATION",
    "reason": "Joining the records team",
}


def _invite(client: Client, **changes: Any) -> Any:
    return post(client, "/api/v1/invitations", {**INVITE, **changes})


def _token_for(invitation_id: str) -> str:
    message = OutboxMessage.objects.get(event_type="identity.invitation_issued", payload__invitation_id=invitation_id)
    return unseal(message.payload["sealed_token"], KeyRing.OUTBOX)


def _accept(token: str, password: str = GOOD_PASSWORD) -> Any:
    return Client().post(
        "/api/v1/invitations/accept", {"token": token, "password": password}, content_type="application/json"
    )


def _error(response: Any) -> dict[str, Any]:
    error: dict[str, Any] = response.json()["error"]
    return error


def test_tries_from_one_network_are_counted_before_the_link_is_read(make_user: MakeUser) -> None:
    token = _token_for(_invite(sign_in(make_user(Role.SYSTEM_ADMIN))).json()["id"])
    assert {_accept(f"unknown-link-{number:020}").status_code for number in range(ACCEPT_LIMIT_PER_HOUR)} == {400}
    limited = [_accept("unknown-link-again-00000"), _accept(token)]
    assert [response.status_code for response in limited] == [429, 429]
    assert _error(limited[0]) == _error(limited[1])
    assert Invitation.objects.get().consumed_at is None


def test_invitation_is_issued_redeemed_once_and_audited(make_user: MakeUser) -> None:
    admin = make_user(Role.SYSTEM_ADMIN)
    response = _invite(sign_in(admin))
    assert response.status_code == 201, response.json()
    body = response.json()
    assert body["email"] == "newcomer@example.invalid"
    assert "token" not in json.dumps(body)
    invitation = Invitation.objects.get(pk=body["id"])
    token = _token_for(body["id"])
    assert len(token) >= 43
    assert invitation.token_digest != token
    assert invitation.expires_at - invitation.created_at == timedelta(hours=48)

    accepted = _accept(token)
    assert accepted.status_code == 201, accepted.json()
    user = AppUser.objects.get(email="newcomer@example.invalid")
    assert accepted.json() == {"user_id": str(user.pk), "email": user.email, "must_enroll_mfa": True}
    assert user.check_password(GOOD_PASSWORD)
    assert RoleGrant.objects.get(user=user).role == Role.RECORDS_STEWARD.value
    assert Invitation.objects.get(pk=invitation.pk).consumed_user_id == user.pk

    second = _accept(token)
    assert second.status_code == 400
    assert _error(second)["message"] == "This invitation is invalid or has expired."
    assert AppUser.objects.filter(email="newcomer@example.invalid").count() == 1
    actions = set(AuditEvent.objects.values_list("action", flat=True))
    assert {"invitation.issue", "invitation.accept"} <= actions


@pytest.mark.parametrize("state", ["expired", "revoked", "unknown"])
def test_unusable_invitations_all_fail_the_same_way(make_user: MakeUser, state: str) -> None:
    admin = make_user(Role.SYSTEM_ADMIN)
    created = _invite(sign_in(admin)).json()
    token = _token_for(created["id"])
    if state == "expired":
        past = timezone.now() - timedelta(hours=1)
        Invitation.objects.filter(pk=created["id"]).update(created_at=past - timedelta(hours=48), expires_at=past)
    elif state == "revoked":
        Invitation.objects.filter(pk=created["id"]).update(revoked_at=timezone.now())
    else:
        token = "x" * 43
    response = _accept(token)
    assert response.status_code == 400
    assert _error(response)["message"] == "This invitation is invalid or has expired."


def test_weak_password_is_refused_without_echoing_it(make_user: MakeUser) -> None:
    admin = make_user(Role.SYSTEM_ADMIN)
    token = _token_for(_invite(sign_in(admin)).json()["id"])
    response = _accept(token, COMMON_WORD)
    assert response.status_code == 400
    assert COMMON_WORD not in response.content.decode()
    assert not AppUser.objects.filter(email="newcomer@example.invalid").exists()
    too_short = _accept(token, TOO_SHORT)
    assert too_short.status_code == 400
    assert TOO_SHORT not in too_short.content.decode()


def test_inviting_needs_step_up_and_an_admin_role(make_user: MakeUser) -> None:
    admin = make_user(Role.SYSTEM_ADMIN)
    no_step_up = _invite(sign_in(admin, step_up=False))
    assert no_step_up.status_code == 403
    assert _error(no_step_up)["code"] == "step_up_required"
    steward = make_user(Role.RECORDS_STEWARD)
    denied = _invite(sign_in(steward))
    assert denied.status_code == 403
    assert _error(denied)["details"]["policy_id"] == "pol.access.invite.v1:role-denied"
    assert not Invitation.objects.exists()


def test_access_administrator_cannot_invite_a_privileged_role(make_user: MakeUser) -> None:
    access_admin = make_user(Role.ACCESS_ADMINISTRATOR)
    response = _invite(sign_in(access_admin), intended_role="System Admin")
    assert response.status_code == 403
    assert _invite(sign_in(access_admin)).status_code == 201


def test_external_role_cannot_be_invited_organization_wide(make_user: MakeUser) -> None:
    response = _invite(sign_in(make_user(Role.SYSTEM_ADMIN)), intended_role="Graduate")
    assert response.status_code == 400


def test_an_invitation_dies_with_its_issuers_authority(make_user: MakeUser) -> None:
    issuer = make_user(Role.SYSTEM_ADMIN)
    make_user(Role.SYSTEM_ADMIN)
    issued = _invite(sign_in(issuer), intended_role="Technical operator")
    assert issued.status_code == 201
    token = _token_for(issued.json()["id"])
    RoleGrant.objects.filter(user=issuer).update(revoked_at=timezone.now())
    response = _accept(token)
    assert response.status_code == 400
    assert not AppUser.objects.filter(email="newcomer@example.invalid").exists()


def test_child_activity_coverage_cannot_be_widened_by_invitation(make_user: MakeUser) -> None:
    event_admin = make_user()
    event_id = str(register_scope(ScopeType.EVENT, "Nakuru 2027").pk)
    grant(event_admin, Role.ACCESS_ADMINISTRATOR, ScopeType.EVENT, scope_id=event_id)
    widened = {"scope_type": "EVENT", "scope_id": event_id, "include_descendants": True}
    response = _invite(sign_in(event_admin), intended_role="Retreat coordinator", **widened)
    assert response.status_code == 403
    assert _error(response)["details"]["policy_id"].endswith(":out-of-scope")


def test_revoking_an_invitation(make_user: MakeUser) -> None:
    client = sign_in(make_user(Role.SYSTEM_ADMIN))
    created = _invite(client).json()
    revoked = post(client, f"/api/v1/invitations/{created['id']}/revoke")
    assert revoked.status_code == 200
    assert revoked.json()["revoked_at"] is not None
    assert post(client, f"/api/v1/invitations/{created['id']}/revoke").status_code == 409
    assert _accept(_token_for(created["id"])).status_code == 400


def test_invitation_list_is_paged(make_user: MakeUser) -> None:
    client = sign_in(make_user(Role.SYSTEM_ADMIN))
    for index in range(3):
        _invite(client, email=f"p{index}@example.invalid")
    page = client.get("/api/v1/invitations?limit=2")
    assert page.status_code == 200
    assert len(page.json()["items"]) == 2
    assert client.get("/api/v1/invitations?limit=500").status_code == 400
    assert client.get("/api/v1/invitations?sort=email").status_code == 400


def test_idempotent_replay_and_mismatch(make_user: MakeUser) -> None:
    client = sign_in(make_user(Role.SYSTEM_ADMIN))
    first = post(client, "/api/v1/invitations", INVITE, key="invite-key-0001")
    replay = post(client, "/api/v1/invitations", INVITE, key="invite-key-0001")
    assert first.status_code == replay.status_code == 201
    assert replay.json() == first.json()
    assert replay.headers["Idempotent-Replayed"] == "true"
    assert Invitation.objects.count() == 1
    mismatch = post(client, "/api/v1/invitations", {**INVITE, "reason": "Something else"}, key="invite-key-0001")
    assert mismatch.status_code == 409
    assert _error(mismatch)["code"] == "idempotency_conflict"
    assert IdempotencyRecord.objects.count() == 1


def test_missing_idempotency_key_is_refused(make_user: MakeUser) -> None:
    client = sign_in(make_user(Role.SYSTEM_ADMIN))
    response = client.post("/api/v1/invitations", INVITE, content_type="application/json")
    assert response.status_code == 400
    assert _error(response)["details"]["header"] == "Idempotency-Key"


def test_failed_requests_are_not_stored_and_can_be_retried(make_user: MakeUser) -> None:
    client = sign_in(make_user(Role.SYSTEM_ADMIN))
    bad = post(client, "/api/v1/invitations", {**INVITE, "intended_role": "Graduate"}, key="retry-key-0001")
    assert bad.status_code == 400
    assert not IdempotencyRecord.objects.exists()


def test_sessions_list_and_revoke_others(make_user: MakeUser) -> None:
    user = make_user(Role.RECORDS_STEWARD)
    laptop, phone = sign_in(user), sign_in(user)
    listed = laptop.get("/api/v1/sessions").json()["items"]
    assert len(listed) == 2
    assert sum(item["is_current"] for item in listed) == 1
    response = post(laptop, "/api/v1/sessions/revoke-others")
    assert response.json() == {"revoked": 1}
    assert phone.get("/api/v1/me").status_code == 401
    assert laptop.get("/api/v1/me").status_code == 200
    assert RestoreTombstone.objects.filter(control_type="session_revoked").count() == 1


def test_revoking_one_session_and_someone_elses(make_user: MakeUser) -> None:
    user, other = make_user(), make_user()
    client, other_client = sign_in(user), sign_in(other)
    other_session = UserSession.objects.get(user=other)
    assert client.delete(f"/api/v1/sessions/{other_session.pk}").status_code == 404
    assert other_client.get("/api/v1/me").status_code == 200
    own = UserSession.objects.get(user=user)
    assert client.delete(f"/api/v1/sessions/{own.pk}").status_code == 204
    assert client.get("/api/v1/me").status_code == 401


def test_me_reports_grants_and_the_current_session(make_user: MakeUser) -> None:
    user = make_user(Role.SCHOLARSHIP_COORDINATOR)
    body = sign_in(user).get("/api/v1/me").json()
    assert body["email"] == user.email
    assert [g["role"] for g in body["grants"]] == ["Scholarship coordinator"]
    assert body["session"]["is_current"] is True
    assert "authorization_revision" not in body
    assert "is_superuser" not in body


def test_anonymous_requests_get_401(make_user: MakeUser) -> None:
    response = Client().get("/api/v1/me")
    assert response.status_code == 401
    assert _error(response)["code"] == "authentication_required"


def test_privileged_role_gets_the_short_session_tier(make_user: MakeUser) -> None:
    admin = make_user(Role.SYSTEM_ADMIN)
    client = sign_in(admin)
    record = UserSession.objects.get(user=admin)
    assert record.is_privileged
    assert record.absolute_expires_at - record.created_at == timedelta(seconds=28800)
    UserSession.objects.filter(pk=record.pk).update(last_seen_at=timezone.now() - timedelta(seconds=1201))
    assert client.get("/api/v1/me").status_code == 401


def test_standard_role_gets_the_long_session_tier(make_user: MakeUser) -> None:
    user = make_user(Role.RECORDS_STEWARD)
    client = sign_in(user)
    record = UserSession.objects.get(user=user)
    assert not record.is_privileged
    assert record.absolute_expires_at - record.created_at == timedelta(seconds=86400)
    UserSession.objects.filter(pk=record.pk).update(last_seen_at=timezone.now() - timedelta(seconds=1201))
    assert client.get("/api/v1/me").status_code == 200
    past = timezone.now() - timedelta(seconds=1)
    UserSession.objects.filter(pk=record.pk).update(created_at=past - timedelta(days=1), absolute_expires_at=past)
    assert client.get("/api/v1/me").status_code == 401


def test_step_up_needs_a_fresh_mfa_record(make_user: MakeUser) -> None:
    user = make_user(Role.SYSTEM_ADMIN)
    client = sign_in(user, step_up=False)
    missing = post(client, "/api/v1/auth/step-up")
    assert missing.status_code == 403
    record_mfa(client, user, seconds_ago=301)
    assert post(client, "/api/v1/auth/step-up").status_code == 403
    record_mfa(client, user)
    response = post(client, "/api/v1/auth/step-up")
    assert response.status_code == 200, response.json()
    assert UserSession.objects.get(user=user).mfa_verified_at is not None
    assert _invite(client).status_code == 201


def test_step_up_expires_after_five_minutes(make_user: MakeUser) -> None:
    admin = make_user(Role.SYSTEM_ADMIN)
    client = sign_in(admin)
    UserSession.objects.filter(user=admin).update(mfa_verified_at=timezone.now() - timedelta(seconds=301))
    assert _error(_invite(client))["code"] == "step_up_required"


def test_another_users_mfa_record_does_not_count(make_user: MakeUser) -> None:
    user, other = make_user(Role.SYSTEM_ADMIN), make_user()
    client = sign_in(user, step_up=False)
    record_mfa(client, other)
    assert post(client, "/api/v1/auth/step-up").status_code == 403


def _grant_body(user: AppUser, **changes: Any) -> dict[str, Any]:
    return {
        "user_id": str(user.pk),
        "role": "Records steward",
        "scope_type": "ORGANIZATION",
        "reason": "Covering for leave",
        **changes,
    }


def test_self_approval_is_refused(make_user: MakeUser) -> None:
    admin = make_user(Role.SYSTEM_ADMIN)
    response = post(sign_in(admin), "/api/v1/grants", _grant_body(admin))
    assert response.status_code == 403
    assert _error(response)["details"]["policy_id"] == "pol.no-self-grant"


def test_grant_lifecycle_bumps_the_revision_and_ends_sessions(make_user: MakeUser) -> None:
    admin, member = make_user(Role.SYSTEM_ADMIN), make_user()
    admin_client, member_client = sign_in(admin), sign_in(member)
    created = post(admin_client, "/api/v1/grants", _grant_body(member, role="Access administrator"))
    assert created.status_code == 201, created.json()
    member.refresh_from_db()
    assert member.authorization_revision == 2  # became privileged
    assert member_client.get("/api/v1/me").status_code == 401  # authorization_changed

    duplicate = post(admin_client, "/api/v1/grants", _grant_body(member, role="Access administrator"))
    assert duplicate.status_code == 409

    member_client = sign_in(member)
    revoked = post(admin_client, f"/api/v1/grants/{created.json()['id']}/revoke", {"reason": "Leave ended"})
    assert revoked.status_code == 200
    member.refresh_from_db()
    assert member.authorization_revision == 3
    assert member_client.get("/api/v1/me").status_code == 401
    assert RestoreTombstone.objects.filter(control_type="grant_revoked", target_id=created.json()["id"]).exists()
    assert post(admin_client, f"/api/v1/grants/{created.json()['id']}/revoke", {"reason": "Again"}).status_code == 409


def test_standard_grant_does_not_bump_the_revision(make_user: MakeUser) -> None:
    admin, member = make_user(Role.SYSTEM_ADMIN), make_user()
    assert post(sign_in(admin), "/api/v1/grants", _grant_body(member)).status_code == 201
    member.refresh_from_db()
    assert member.authorization_revision == 1


@pytest.mark.parametrize("role", ["Graduate", "School representative"])
def test_external_roles_cannot_be_granted_organization_wide(make_user: MakeUser, role: str) -> None:
    admin, member = make_user(Role.SYSTEM_ADMIN), make_user()
    client = sign_in(admin)
    assert post(client, "/api/v1/grants", _grant_body(member, role=role)).status_code == 400
    scoped = _grant_body(member, role=role, scope_type="SCHOOL", scope_ref="Alliance High")
    assert post(client, "/api/v1/grants", scoped).status_code == 201


def test_access_administrator_cannot_grant_privileged_or_safeguarding_access(make_user: MakeUser) -> None:
    access_admin, member = make_user(Role.ACCESS_ADMINISTRATOR), make_user()
    client = sign_in(access_admin)
    assert post(client, "/api/v1/grants", _grant_body(member, role="System Admin")).status_code == 403
    safeguarding = _grant_body(member, role="Mentor or survey coordinator", has_safeguarding_grant=True)
    # The refusal names the missing appointment, which this administrator cannot propose.
    assert post(client, "/api/v1/grants", safeguarding).status_code == 409
    proposal = {"target_user_id": str(member.pk), "scope_type": "ORGANIZATION", "clearance": "added_clearance"}
    proposal |= {"vetting_reference": "VET-7", "reason": "Cover"}
    assert post(client, "/api/v1/safeguarding-appointments", proposal).status_code == 403
    assert not RoleGrant.objects.filter(user=member).exists()


def test_only_the_custodians_who_agreed_can_appoint_a_focal_point(make_user: MakeUser) -> None:
    plain_admin, member = make_user(Role.SYSTEM_ADMIN), make_user()
    cleared_admin = make_user()
    grant(cleared_admin, Role.SYSTEM_ADMIN, has_safeguarding_grant=True)
    focal_point = _grant_body(member, role="Safeguarding focal point")

    for admin in (plain_admin, cleared_admin):
        assert post(sign_in(admin), "/api/v1/grants", focal_point).status_code == 409
        assert _invite(sign_in(admin), intended_role="Safeguarding focal point").status_code == 400
    assert not RoleGrant.objects.filter(user=member).exists()

    appointment = appoint_to_safeguarding(member, plain_admin, cleared_admin)
    refused = post(sign_in(make_user(Role.SYSTEM_ADMIN)), "/api/v1/grants", focal_point)
    assert refused.status_code == 403
    assert _error(refused)["details"]["policy_id"] == "pol.safeguarding.custodian"

    assert post(sign_in(plain_admin), "/api/v1/grants", focal_point).status_code == 201
    appointment.refresh_from_db()
    assert (appointment.status, appointment.consumed_grant) == ("consumed", RoleGrant.objects.get(user=member))


def test_the_last_system_admin_cannot_be_removed(make_user: MakeUser) -> None:
    admin, other = make_user(Role.SYSTEM_ADMIN), make_user(Role.SYSTEM_ADMIN)
    own_grant = RoleGrant.objects.get(user=admin)
    other_grant = RoleGrant.objects.get(user=other)
    revoke_role_grant(admin, other_grant.pk, "Rotation")
    with pytest.raises(Exception, match="last active System Admin"):
        revoke_role_grant(admin, own_grant.pk, "Leaving")


def test_an_admin_grant_that_will_expire_does_not_count_as_the_last_admin(make_user: MakeUser) -> None:
    admin, temporary = make_user(Role.SYSTEM_ADMIN), make_user()
    grant(temporary, Role.SYSTEM_ADMIN, valid_until=timezone.now() + timedelta(hours=1))
    with pytest.raises(Exception, match="last active System Admin"):
        revoke_role_grant(temporary, RoleGrant.objects.get(user=admin).pk, "Handing over")


def test_an_expired_grant_does_not_block_giving_the_role_again(make_user: MakeUser) -> None:
    admin, member = make_user(Role.SYSTEM_ADMIN), make_user()
    old = grant(member, Role.RECORDS_STEWARD, valid_from=timezone.now() - timedelta(days=2))
    RoleGrant.objects.filter(pk=old.pk).update(valid_until=timezone.now() - timedelta(days=1))
    assert post(sign_in(admin), "/api/v1/grants", _grant_body(member)).status_code == 201
    assert RoleGrant.objects.get(pk=old.pk).revoked_at is not None


def test_revoking_safeguarding_access_needs_safeguarding_clearance(make_user: MakeUser) -> None:
    access_admin, member = make_user(Role.ACCESS_ADMINISTRATOR), make_user()
    cleared = grant(member, Role.MENTOR_SURVEY_COORDINATOR, has_safeguarding_grant=True)
    response = post(sign_in(access_admin), f"/api/v1/grants/{cleared.pk}/revoke", {"reason": "Moved on"})
    assert response.status_code == 403
    assert _error(response)["details"]["policy_id"].endswith(":safeguarding-denied")


def test_access_administrator_cannot_disable_a_privileged_account(make_user: MakeUser) -> None:
    access_admin, target = make_user(Role.ACCESS_ADMINISTRATOR), make_user(Role.SYSTEM_ADMIN)
    make_user(Role.SYSTEM_ADMIN)
    with pytest.raises(PermissionDeniedError):
        disable_user(access_admin, target.pk, "Suspicious")
    target.refresh_from_db()
    assert target.is_active


def test_grants_list_needs_access_view(make_user: MakeUser) -> None:
    assert sign_in(make_user(Role.RECORDS_STEWARD)).get("/api/v1/grants").status_code == 403
    listed = sign_in(make_user(Role.SYSTEM_ADMIN)).get("/api/v1/grants?limit=10")
    assert listed.status_code == 200
    assert listed.json()["items"]


def test_disabling_a_user_revokes_sessions_and_writes_a_tombstone(make_user: MakeUser) -> None:
    admin, member = make_user(Role.SYSTEM_ADMIN), make_user(Role.RECORDS_STEWARD)
    member_client = sign_in(member)
    disable_user(admin, member.pk, "Left the organization")
    member.refresh_from_db()
    assert not member.is_active
    assert UserSession.objects.filter(user=member, revoked_at__isnull=True).count() == 0
    assert member_client.get("/api/v1/me").status_code == 401
    assert RestoreTombstone.objects.filter(control_type="user_deactivated", target_id=member.pk).exists()


def test_recovery_needs_a_second_administrator(make_user: MakeUser) -> None:
    first, second = make_user(Role.SYSTEM_ADMIN), make_user(Role.ACCESS_ADMINISTRATOR)
    target = make_user(Role.RECORDS_STEWARD)
    Authenticator.objects.create(user=target, type=Authenticator.Type.TOTP, data={"secret": "sealed"})
    target_client = sign_in(target)
    first_client, second_client = sign_in(first), sign_in(second)

    created = post(first_client, "/api/v1/mfa-recovery", {"user_id": str(target.pk), "reason": "Lost phone"})
    assert created.status_code == 201, created.json()
    request_id = created.json()["id"]
    assert post(first_client, "/api/v1/mfa-recovery", {"user_id": str(target.pk), "reason": "Again"}).status_code == 409

    self_approval = post(first_client, f"/api/v1/mfa-recovery/{request_id}/approve")
    assert self_approval.status_code == 403
    assert _error(self_approval)["details"]["policy_id"].endswith(":separation-of-duties")

    approved = post(second_client, f"/api/v1/mfa-recovery/{request_id}/approve")
    assert approved.status_code == 200, approved.json()
    assert approved.json()["status"] == "completed"
    assert approved.json()["approved_by_id"] == str(second.pk)
    target.refresh_from_db()
    assert target.must_enroll_mfa
    assert not Authenticator.objects.filter(user=target).exists()
    assert target_client.get("/api/v1/me").status_code == 401
    assert post(second_client, f"/api/v1/mfa-recovery/{request_id}/approve").status_code == 409
    assert not target.has_usable_password()
    assert OutboxMessage.objects.filter(
        event_type="identity.password_reset_required", payload__user_id=str(target.pk)
    ).exists()
    assert RestoreTombstone.objects.filter(control_type="mfa_reset", target_id=target.pk).exists()


def test_only_system_admins_recover_a_privileged_account(make_user: MakeUser) -> None:
    first, second = make_user(Role.ACCESS_ADMINISTRATOR), make_user(Role.ACCESS_ADMINISTRATOR)
    target = make_user(Role.SYSTEM_ADMIN)
    refused = post(sign_in(first), "/api/v1/mfa-recovery", {"user_id": str(target.pk), "reason": "Lost key"})
    assert refused.status_code == 403
    assert _error(refused)["details"]["policy_id"] == "pol.access.grantPrivileged.v1:role-denied"

    admin = make_user(Role.SYSTEM_ADMIN)
    created = post(sign_in(admin), "/api/v1/mfa-recovery", {"user_id": str(target.pk), "reason": "Lost key"})
    assert created.status_code == 201
    approval = post(sign_in(second), f"/api/v1/mfa-recovery/{created.json()['id']}/approve")
    assert approval.status_code == 403
    assert MfaRecoveryRequest.objects.get(pk=created.json()["id"]).status == "pending"


def test_restore_replay_removes_authenticators_a_reset_had_removed(make_user: MakeUser) -> None:
    first, second, target = make_user(Role.SYSTEM_ADMIN), make_user(Role.SYSTEM_ADMIN), make_user()
    lost = Authenticator.objects.create(user=target, type=Authenticator.Type.TOTP, data={})
    created = post(sign_in(first), "/api/v1/mfa-recovery", {"user_id": str(target.pk), "reason": "Lost phone"})
    assert post(sign_in(second), f"/api/v1/mfa-recovery/{created.json()['id']}/approve").status_code == 200

    # A restore brings the lost device back; the holder has since enrolled a new one.
    Authenticator.objects.create(pk=lost.pk, user=target, type=lost.type, data={}, created_at=lost.created_at)
    replacement = Authenticator.objects.create(user=target, type=Authenticator.Type.WEBAUTHN, data={})
    summary = replay_restore_controls(now=timezone.now())
    assert summary.as_dict()["mfa_resets"] == 1
    assert list(Authenticator.objects.filter(user=target)) == [replacement]
    assert replay_restore_controls(now=timezone.now()).as_dict()["mfa_resets"] == 0


def test_target_cannot_approve_their_own_recovery(make_user: MakeUser) -> None:
    requester, target = make_user(Role.SYSTEM_ADMIN), make_user(Role.ACCESS_ADMINISTRATOR)
    created = post(sign_in(requester), "/api/v1/mfa-recovery", {"user_id": str(target.pk), "reason": "Lost key"})
    response = post(sign_in(target), f"/api/v1/mfa-recovery/{created.json()['id']}/approve")
    assert response.status_code == 403
    assert MfaRecoveryRequest.objects.get().status == "pending"


def test_recovery_can_be_rejected_and_expires(make_user: MakeUser) -> None:
    first, second, target = make_user(Role.SYSTEM_ADMIN), make_user(Role.SYSTEM_ADMIN), make_user()
    first_client, second_client = sign_in(first), sign_in(second)
    created = post(first_client, "/api/v1/mfa-recovery", {"user_id": str(target.pk), "reason": "Suspicious"}).json()
    rejected = post(second_client, f"/api/v1/mfa-recovery/{created['id']}/reject")
    assert rejected.json()["status"] == "rejected"
    again = post(first_client, "/api/v1/mfa-recovery", {"user_id": str(target.pk), "reason": "Second try"}).json()
    past = timezone.now() - timedelta(seconds=1)
    MfaRecoveryRequest.objects.filter(pk=again["id"]).update(created_at=past - timedelta(days=1), expires_at=past)
    late = post(second_client, f"/api/v1/mfa-recovery/{again['id']}/approve")
    assert late.status_code == 409
    assert _error(late)["message"] == "This recovery request is expired."
    listed = first_client.get("/api/v1/mfa-recovery").json()["items"]
    assert {item["id"]: item["status"] for item in listed}[again["id"]] == "expired"
    assert post(first_client, "/api/v1/mfa-recovery", {"user_id": str(target.pk), "reason": "Third"}).status_code == 201


@pytest.mark.security_restore
def test_restore_replay_reapplies_controls_idempotently(make_user: MakeUser) -> None:
    admin = make_user(Role.SYSTEM_ADMIN)
    member = make_user(Role.RECORDS_STEWARD)
    other = make_user()
    scoped = grant(other, Role.EVENT_COORDINATOR, ScopeType.ORGANIZATION)
    sign_in(member)
    disable_user(admin, member.pk, "Left")
    revoke_role_grant(admin, scoped.pk, "Moved team")

    # A restore from a backup taken before those changes brings the old rows back.
    with rls_transaction(SYSTEM_CONTEXT):
        AppUser.objects.filter(pk=member.pk).update(is_active=True, deactivated_at=None)
    UserSession.objects.filter(user=member).update(revoked_at=None, revoked_reason="")
    with restored_from_backup():
        RoleGrant.objects.filter(pk=scoped.pk).update(revoked_at=None, revoked_by=None)

    summary = replay_restore_controls(now=timezone.now()).as_dict()
    assert (summary["users_deactivated"], summary["grants_revoked"], summary["sessions_revoked"]) == (1, 1, 1)
    member.refresh_from_db()
    assert not member.is_active
    assert RoleGrant.objects.get(pk=scoped.pk).revoked_at is not None

    again = replay_restore_controls(now=timezone.now()).as_dict()
    assert (again["users_deactivated"], again["grants_revoked"], again["sessions_revoked"]) == (0, 0, 0)
    out = io.StringIO()
    call_command("kh_replay_restore_controls", stdout=out)
    assert json.loads(out.getvalue())["restore_controls"]["tombstones"] == 2


def test_bootstrap_admin_is_idempotent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KH_BOOTSTRAP_ADMIN_PASSWORD", GOOD_PASSWORD)
    out = io.StringIO()
    call_command("kh_bootstrap_admin", "--email", "Root@Example.invalid", stdout=out)
    admin = AppUser.objects.get(email="root@example.invalid")
    assert admin.must_enroll_mfa
    assert admin.check_password(GOOD_PASSWORD)
    assert RoleGrant.objects.filter(user=admin, role="System Admin", scope_type="ORGANIZATION").count() == 1
    monkeypatch.setenv("KH_BOOTSTRAP_ADMIN_PASSWORD", "a different password entirely")
    call_command("kh_bootstrap_admin", "--email", "root@example.invalid", stdout=out)
    admin.refresh_from_db()
    assert admin.check_password(GOOD_PASSWORD)
    assert RoleGrant.objects.filter(user=admin).count() == 1
    assert "nothing changed" in out.getvalue()


def test_bootstrap_admin_refuses_a_weak_password(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KH_BOOTSTRAP_ADMIN_PASSWORD", "password")
    with pytest.raises(CommandError):
        call_command("kh_bootstrap_admin", "--email", "root@example.invalid", stdout=io.StringIO())
    assert not AppUser.objects.exists()


def test_bootstrap_admin_can_add_safeguarding_clearance(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KH_BOOTSTRAP_ADMIN_PASSWORD", GOOD_PASSWORD)
    out = io.StringIO()
    call_command("kh_bootstrap_admin", "--email", "root@example.invalid", stdout=out)
    admin = AppUser.objects.get(email="root@example.invalid")
    assert not RoleGrant.objects.get(user=admin).has_safeguarding_grant

    call_command("kh_bootstrap_admin", "--email", "root@example.invalid", "--safeguarding", stdout=out)
    plain, cleared = RoleGrant.objects.filter(user=admin).order_by("created_at")
    assert (plain.revoked_at is None, cleared.has_safeguarding_grant) == (False, True)
    admin.refresh_from_db()
    assert admin.authorization_revision == 3
    assert "now has safeguarding clearance" in out.getvalue()
    assert AuditEvent.objects.filter(action="user.bootstrap_admin", metadata__granted_safeguarding=True).count() == 1

    call_command("kh_bootstrap_admin", "--email", "root@example.invalid", "--safeguarding", stdout=out)
    assert RoleGrant.objects.count() == 2
    assert out.getvalue().endswith("nothing changed.\n")


def test_bootstrap_admin_created_with_safeguarding_clearance(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KH_BOOTSTRAP_ADMIN_PASSWORD", GOOD_PASSWORD)
    call_command("kh_bootstrap_admin", "--email", "root@example.invalid", "--safeguarding", stdout=io.StringIO())
    assert RoleGrant.objects.get(user__email="root@example.invalid").has_safeguarding_grant


def test_a_recovered_account_can_set_a_new_password_by_email(
    make_user: MakeUser, django_capture_on_commit_callbacks: Any
) -> None:
    first, second, target = make_user(Role.SYSTEM_ADMIN), make_user(Role.SYSTEM_ADMIN), make_user()
    created = post(sign_in(first), "/api/v1/mfa-recovery", {"user_id": str(target.pk), "reason": "Lost phone"})
    assert post(sign_in(second), f"/api/v1/mfa-recovery/{created.json()['id']}/approve").status_code == 200
    mail.outbox.clear()
    with django_capture_on_commit_callbacks(execute=True):
        response = Client().post(
            "/api/v1/auth/password/request", {"email": target.email}, content_type="application/json"
        )
    assert response.status_code == 200, response.json()
    assert [message.to for message in mail.outbox] == [[target.email]]

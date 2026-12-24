"""A stored response is sent again only while its record is still open to the caller."""

from __future__ import annotations

from typing import Any

import pytest
from django.test import Client
from django.utils import timezone

from apps.identity.domain.policy import Action
from apps.identity.domain.roles import Role
from apps.identity.services import grants
from apps.platform.domain.errors import NotFoundError, PermissionDeniedError
from apps.platform.models import AuditEvent
from apps.platform.services import sensitive_reads
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.teams.services import replays
from tests.conftest import sign_in
from tests.teams.support import REASON, Team, account_of, fresh, person, send

pytestmark = pytest.mark.django_db


def _replays() -> int:
    with rls_transaction(SYSTEM_CONTEXT):
        return AuditEvent.objects.filter(action="team.replay").count()


def test_every_write_is_checked_again_before_its_answer_is_repeated(team: Team) -> None:
    client, admin = sign_in(team.manager), sign_in(team.admin)
    owner, taker = team.member(), team.member()
    duty, task, archived = team.duty(owner), team.task(owner), team.archived()
    account = {"user_id": str(person().pk)}
    handover = {"to_member_id": str(taker.pk), "until_date": "2030-01-01"}
    writes: list[tuple[Client, str, str, object, int | None]] = [
        (client, "POST", "team-members", {"name": "Amina Otieno"}, None),
        (client, "PATCH", f"team-members/{owner.pk}", {"county": "Meru"}, 1),
        (admin, "POST", f"team-members/{owner.pk}/account-link", account, 2),
        (admin, "DELETE", f"team-members/{owner.pk}/account-link", None, 3),
        (client, "POST", "duties", {"member_id": str(owner.pk), "duty": "PSS"}, None),
        (client, "POST", f"duties/{duty.pk}/handover", handover, 1),
        (client, "POST", "tasks", {"title": "Plan", "owner_id": str(owner.pk)}, None),
        (client, "POST", f"tasks/{task.pk}/transition", {"command": "START"}, 1),
        (client, "POST", f"tasks/{task.pk}/archive", {"reason": REASON}, 2),
        (admin, "DELETE", f"team-members/{archived.pk}", None, archived.version),
    ]
    for number, (sender, method, path, body, version) in enumerate(writes, start=1):
        first, again = (send(sender, method, path, body, version=version, key=path) for _ in range(2))
        assert first.status_code in {200, 201, 204}, (path, first.content)
        assert again["Idempotent-Replayed"] == "true"
        assert again.content == first.content == b"" or again.json() == first.json()
        assert again.get("ETag") == first.get("ETag")
        assert _replays() == number, path
    assert fresh(task).version == 3


def test_a_key_belongs_to_the_whole_address(team: Team) -> None:
    client, body = sign_in(team.manager), {"name": "Amina Otieno"}
    assert send(client, "POST", "team-members", body, key="one").status_code == 201
    for path, changed in (("team-members?from=elsewhere", body), ("team-members", {"name": "Brian Kamau"})):
        refused = send(client, "POST", path, changed, key="one")
        assert (refused.status_code, refused.json()["error"]["code"]) == (409, "idempotency_conflict")


def test_a_replay_uses_the_reading_budget(team: Team) -> None:
    client, body = sign_in(team.manager), {"name": "Amina Otieno"}
    made = send(client, "POST", "team-members", body, key="one").json()
    seen: list[sensitive_reads.SensitiveRead] = []
    previous = sensitive_reads.register_sensitive_read_guard(seen.append)
    try:
        send(client, "POST", "team-members", body, key="one")
    finally:
        sensitive_reads.register_sensitive_read_guard(previous)
    assert [read.record_ids for read in seen] == [(made["id"],)]


@pytest.mark.security_authz
def test_a_replay_is_refused_once_the_record_is_closed_to_the_caller(team: Team) -> None:
    owner = team.member_with_account(person(Role.CONTENT_EDITOR))
    account = account_of(owner)
    task, client = team.task(owner), sign_in(account)

    def start() -> Any:
        return send(client, "POST", f"tasks/{task.pk}/transition", {"command": "START"}, version=1, key="start")

    assert start().status_code == 200
    assert start().status_code == 200
    gave = send(sign_in(team.manager), "PATCH", f"tasks/{task.pk}", {"owner_id": str(team.member().pk)}, version=2)
    assert gave.status_code == 200, gave.content
    assert start().status_code == 404
    assert _replays() == 1


@pytest.mark.security_authz
def test_an_answer_naming_an_account_is_only_for_those_who_may_still_see_it(team: Team) -> None:
    member, coordinator, now = team.member_with_account(), person(Role.EVENT_COORDINATOR), timezone.now()
    manage = Action.TEAM_MANAGE
    replays.confirm_member_replay(coordinator, member.pk, manage, shows_account=False, now=now)
    with pytest.raises(PermissionDeniedError):
        replays.confirm_member_replay(coordinator, member.pk, manage, shows_account=True, now=now)
    with pytest.raises(PermissionDeniedError):
        replays.confirm_deletion_replay(coordinator, member.pk, now=now)
    with pytest.raises(NotFoundError):
        replays.confirm_duty_replay(person(Role.CONTENT_EDITOR), team.duty().pk, now=now)


@pytest.mark.security_authz
def test_a_withdrawn_role_closes_the_replay(team: Team) -> None:
    coordinator = person(Role.EVENT_COORDINATOR)
    client, body = sign_in(coordinator), {"name": "Amina Otieno"}
    assert send(client, "POST", "team-members", body, key="one").status_code == 201
    with rls_transaction(SYSTEM_CONTEXT):
        held = coordinator.role_grants.get()
    grants.revoke_role_grant(team.admin, held.pk, REASON, now=timezone.now())
    assert send(client, "POST", "team-members", body, key="one").status_code in {401, 403}
    assert _replays() == 0

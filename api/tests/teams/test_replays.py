"""A retried write keeps nothing personal, and its answer is read again under today's access."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from django.test import Client
from django.utils import timezone

from apps.identity.domain.roles import Role
from apps.identity.services import grants
from apps.platform.domain.errors import PermissionDeniedError
from apps.platform.models import AuditEvent, IdempotencyRecord
from apps.platform.services import sensitive_reads
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.teams.services import replays
from tests.conftest import sign_in
from tests.people import new_beneficiary, new_school
from tests.teams.support import REASON, Team, account_of, erase, fresh, person, send
from tests.test_retried_writes import TEAMS, retried_routes, stored

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def controls(tmp_path: Path, settings: Any) -> None:
    settings.RESTORE_CONTROL_DIRECTORY = str(tmp_path / "controls")


def _confirmed_deletions() -> int:
    with rls_transaction(SYSTEM_CONTEXT):
        return AuditEvent.objects.filter(action="team.replay").count()


@dataclass(slots=True)
class Writes:
    """One write of each kind, about two people and a graduate, ready to be sent again."""

    team: Team
    owner_id: str = ""
    taker_id: str = ""
    graduate_id: uuid.UUID = field(default_factory=lambda: new_beneficiary(new_school()).pk)
    sent: list[tuple[Client, str, str, object, int | None, str]] = field(default_factory=list)
    used: set[str] = field(default_factory=set)

    def __call__(self, client: Client, method: str, path: str, body: object = None, version: int | None = None) -> Any:
        key = uuid.uuid4().hex
        first = send(client, method, path, body, version=version, key=key)
        assert first.status_code in {200, 201}, (path, first.content)
        assert "Idempotent-Replayed" not in first
        self.sent.append((client, method, path, body, version, key))
        self.used.add(f"{first.resolver_match.url_name}:{method}")
        again = send(client, method, path, body, version=version, key=key)
        assert (again.status_code, again.json(), again.get("ETag")) == (
            first.status_code,
            first.json(),
            first.get("ETag"),
        ), path
        assert again["Idempotent-Replayed"] == "true"
        return first.json()

    def again(self) -> list[tuple[str, Any]]:
        return [
            (path, send(client, method, path, body, version=version, key=key))
            for client, method, path, body, version, key in self.sent
        ]

    def again_after_an_erasure(self) -> list[tuple[str, Any]]:
        """Sends each again and checks that one about whoever was erased is refused, and any other is answered."""
        with rls_transaction(SYSTEM_CONTEXT):
            emptied = set(IdempotencyRecord.objects.filter(request_hash="").values_list("key", flat=True))
        assert emptied
        answers = self.again()
        for (*_, key), (path, answer) in zip(self.sent, answers, strict=True):
            if key in emptied:
                assert (answer.status_code, answer.json()["error"]["code"]) == (409, "idempotency_conflict"), path
            else:
                assert answer.status_code in {200, 201, 404}, (path, answer.content)
        return answers


@pytest.fixture
def writes(team: Team) -> Writes:
    every = Writes(team)
    client, admin = sign_in(team.manager), sign_in(team.admin)
    owner = every(client, "POST", "team-members", {"name": "Amina Otieno", "county": "Kisumu"})
    taker = every(client, "POST", "team-members", {"name": "Brian Kamau", "county": "Turkana"})
    every.owner_id, every.taker_id = owner["id"], taker["id"]
    one = f"team-members/{owner['id']}"
    every(client, "PATCH", one, {"county": "Marsabit", "graduate_id": every.graduate_id}, 1)
    every(admin, "POST", f"{one}/account-link", {"user_id": person().pk}, 2)
    every(admin, "DELETE", f"{one}/account-link", None, 3)
    every(client, "POST", f"{one}/archive", {"reason": "Moved to Lodwar"}, 4)
    every(client, "POST", f"{one}/restore", None, 5)
    duty = every(client, "POST", "duties", {"member_id": owner["id"], "duty": "PSS"})
    every(client, "PATCH", f"duties/{duty['id']}", {"from_date": "2029-01-01"}, 1)
    every(client, "POST", f"duties/{duty['id']}/handover", {"to_member_id": taker["id"], "until_date": "2030-01-01"}, 2)
    about = {
        "title": "Visit the aunt",
        "description": f"Ask about {owner['id']}",
        "graduate_id": every.graduate_id,
        "collaborator_ids": [taker["id"]],
    }
    task = every(client, "POST", "tasks", {**about, "owner_id": owner["id"]})
    one = f"tasks/{task['id']}"
    every(client, "PATCH", one, {"title": "Visit the aunt twice"}, 1)
    every(client, "POST", f"{one}/transition", {"command": "BLOCK", "reason": "The aunt is away"}, 2)
    every(client, "POST", f"{one}/archive", {"reason": "The aunt moved"}, 3)
    every(client, "POST", f"{one}/restore", None, 4)
    return every


@pytest.mark.security_authz
def test_every_write_answers_a_retry_the_same_and_stores_only_an_id(writes: Writes) -> None:
    assert writes.used == retried_routes(TEAMS)
    bodies = stored()
    assert len(bodies) == len(writes.sent)
    assert all(set(body) == {"id"} for body in bodies), bodies


PERSONAL = ("Amina", "Kisumu", "Marsabit", "Lodwar", "aunt")


@pytest.mark.security_authz
@pytest.mark.parametrize("who", ["owner", "graduate"])
def test_no_retry_brings_back_what_was_erased(writes: Writes, who: str) -> None:
    if who == "owner":
        erase(writes.team, "team_member", uuid.UUID(writes.owner_id))
        gone: tuple[str, ...] = (*PERSONAL, str(writes.graduate_id))
    else:
        erase(writes.team, "beneficiary", writes.graduate_id)
        gone = ("aunt", str(writes.graduate_id))
    answers = writes.again_after_an_erasure()
    if who == "graduate":
        # A graduate on the team stays a member in their own right, so only the tasks about them are refused.
        assert {path.partition("/")[0] for path, answer in answers if answer.status_code == 409} == {"tasks"}
        assert all(answer.status_code == 409 for path, answer in answers if path.startswith("tasks"))
    for path, answer in answers:
        said = answer.content.decode()
        assert '"erased": true' not in said, path
        assert not [word for word in gone if word in said], (path, said)
    with rls_transaction(SYSTEM_CONTEXT):
        assert not [word for word in PERSONAL if word in json.dumps(stored())]


@pytest.mark.security_authz
def test_a_retry_after_the_next_holder_was_erased_does_not_name_them(writes: Writes) -> None:
    erase(writes.team, "team_member", uuid.UUID(writes.taker_id))
    for path, answer in writes.again_after_an_erasure():
        assert not [word for word in ("Brian", "Turkana") if word in answer.content.decode()], path


def test_a_repeated_deletion_is_confirmed_and_recorded(team: Team) -> None:
    admin, archived = sign_in(team.admin), team.archived()
    first, again = (
        send(admin, "DELETE", f"team-members/{archived.pk}", version=archived.version, key="gone") for _ in range(2)
    )
    assert (first.status_code, again.status_code, again.content) == (204, 204, b"")
    assert again["Idempotent-Replayed"] == "true"
    assert _confirmed_deletions() == 1
    with pytest.raises(PermissionDeniedError):
        replays.confirm_deletion_replay(person(Role.EVENT_COORDINATOR), archived.pk, now=timezone.now())


def test_a_retry_returns_the_record_as_it_is_by_then(team: Team) -> None:
    client, task = sign_in(team.manager), team.task()
    path = f"tasks/{task.pk}"
    send(client, "PATCH", path, {"title": "First"}, version=1, key="one")
    send(client, "PATCH", path, {"title": "Second"}, version=2)
    again = send(client, "PATCH", path, {"title": "First"}, version=1, key="one")
    assert (again.json()["title"], again["ETag"], fresh(task).version) == ("Second", '"3"', 3)


def test_a_key_belongs_to_the_whole_address(team: Team) -> None:
    client, body = sign_in(team.manager), {"name": "Amina Otieno"}
    assert send(client, "POST", "team-members", body, key="one").status_code == 201
    for path, changed in (("team-members?from=elsewhere", body), ("team-members", {"name": "Brian Kamau"})):
        refused = send(client, "POST", path, changed, key="one")
        assert (refused.status_code, refused.json()["error"]["code"]) == (409, "idempotency_conflict")


def test_each_retry_counts_as_one_read(writes: Writes) -> None:
    seen: list[sensitive_reads.SensitiveRead] = []
    previous = sensitive_reads.register_sensitive_read_guard(seen.append)
    try:
        writes.again()
    finally:
        sensitive_reads.register_sensitive_read_guard(previous)
    assert len(seen) == len(writes.sent)
    assert seen[0].record_ids == (writes.owner_id,)
    handover = next(read for (_, _, path, *_), read in zip(writes.sent, seen, strict=True) if "handover" in path)
    assert set(handover.record_ids) == {writes.owner_id, writes.taker_id}


@pytest.mark.security_authz
def test_a_retry_is_refused_once_the_record_is_closed_to_the_caller(team: Team) -> None:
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


@pytest.mark.security_authz
def test_a_withdrawn_role_closes_the_retry(team: Team) -> None:
    coordinator = person(Role.EVENT_COORDINATOR)
    client, body = sign_in(coordinator), {"name": "Amina Otieno"}
    assert send(client, "POST", "team-members", body, key="one").status_code == 201
    with rls_transaction(SYSTEM_CONTEXT):
        held = coordinator.role_grants.get()
    grants.revoke_role_grant(team.admin, held.pk, REASON, now=timezone.now())
    assert send(client, "POST", "team-members", body, key="one").status_code in {401, 403}

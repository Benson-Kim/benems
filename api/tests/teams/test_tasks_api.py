from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

import pytest
from django.utils import timezone

from apps.identity.domain.roles import Role
from apps.identity.models import AppUser
from apps.platform.models import AuditEvent, OutboxMessage
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.teams.domain.enums import TaskCommand
from apps.teams.domain.rules import PARTICIPANT_POLICY, organization_date
from apps.teams.models import Task
from apps.teams.services import members
from tests.conftest import grant, sign_in
from tests.teams.support import REASON, Team, account_of, fresh, match, person, scoped, send

pytestmark = pytest.mark.django_db


def _path(task: Task, step: str = "") -> str:
    return f"tasks/{task.pk}{step}"


def _code(response: Any) -> tuple[int, str]:
    return response.status_code, response.json()["error"]["code"]


def _ids(client: Any, query: str = "") -> set[str]:
    response = client.get(f"/api/v1/tasks?{query}")
    assert response.status_code == 200, response.content
    return {item["id"] for item in response.json()["items"]}


def test_a_task_is_made_read_and_changed(team: Team) -> None:
    owner, helper = team.member("Amina Otieno"), team.member("Brian Kamau")
    client = sign_in(team.manager)
    body = {
        "title": "  Book   the bus ",
        "owner_id": str(owner.pk),
        "collaborator_ids": [str(helper.pk)],
        "event_id": str(team.event.pk),
        "session_id": str(team.session.pk),
        "due_date": "2026-01-01",
        "required_for_event": True,
    }
    made = send(client, "POST", "tasks", body)
    assert made.status_code == 201, made.content
    task = made.json()
    assert (task["title"], task["owner_name"], task["state"]) == ("Book the bus", "Amina Otieno", "TODO")
    assert task["collaborators"] == [{"member_id": str(helper.pk), "name": "Brian Kamau"}]
    assert (task["event_name"], task["session_name"]) == (team.event.name, team.session.name)
    assert (task["is_overdue"], task["can_manage"]) == (True, True)
    assert task["allowed_commands"] == ["START", "BLOCK", "COMPLETE", "CANCEL"]

    path = f"tasks/{task['id']}"
    changed = send(client, "PATCH", path, {"description": "Two buses", "collaborator_ids": []}, version=1)
    assert changed.status_code == 200, changed.content
    after = changed.json()
    assert (after["description"], after["collaborators"], after["title"]) == ("Two buses", [], "Book the bus")
    assert client.get(f"/api/v1/{path}").json() == after
    assert _code(send(client, "PATCH", path, {"title": "x"}, version=1)) == (412, "precondition_failed")
    assert _code(send(client, "PATCH", path, {"title": "x"})) == (428, "precondition_required")
    assert send(client, "PATCH", path, {"title": None}, version=2).status_code == 400
    assert send(client, "PATCH", path, {}, version=2).status_code == 400


def test_a_task_names_real_people_and_places(team: Team) -> None:
    owner, client = team.member(), sign_in(team.manager)
    elsewhere = str(team.other_event.pk)

    def make(**changes: object) -> Any:
        return send(client, "POST", "tasks", {"title": "Plan", "owner_id": str(owner.pk)} | changes)

    for wrong in (
        {"collaborator_ids": [str(owner.pk)]},
        {"required_for_event": True},
        {"session_id": str(team.session.pk)},
        {"session_id": str(team.session.pk), "event_id": elsewhere},
        {"event_id": str(uuid.uuid4())},
        {"event_id": str(team.school.pk)},
        {"title": " "},
        {"state": "DONE"},
    ):
        assert make(**wrong).status_code == 400, wrong
    assert make(owner_id=str(uuid.uuid4())).status_code == 404
    gone = str(team.archived().pk)
    for people in ({"owner_id": gone}, {"collaborator_ids": [gone]}):
        assert _code(make(**people)) == (409, "team_member_unavailable")


def test_giving_a_task_to_someone_else(team: Team) -> None:
    first, second = team.member("Amina Otieno"), team.member("Brian Kamau")
    task = team.task(first, collaborator_ids=(second.pk,))
    client = sign_in(team.manager)
    still_there = send(client, "PATCH", _path(task), {"owner_id": str(second.pk)}, version=1)
    assert still_there.status_code == 400
    swap = {"owner_id": str(second.pk), "collaborator_ids": [str(first.pk)]}
    swapped = send(client, "PATCH", _path(task), swap, version=1).json()
    assert (swapped["owner_name"], swapped["collaborators"][0]["name"]) == ("Brian Kamau", "Amina Otieno")
    history = client.get(f"/api/v1/{_path(task, '/history')}").json()["items"]
    assert [(step["kind"], step["from_owner_name"], step["to_owner_name"]) for step in history] == [
        ("ASSIGNED", "Amina Otieno", "Brian Kamau"),
        ("CREATED", None, "Amina Otieno"),
    ]
    with rls_transaction(SYSTEM_CONTEXT):
        told = [
            message.payload["member_id"]
            for message in OutboxMessage.objects.filter(event_type="team.task.assigned").order_by("created_at")
        ]
    assert told == [str(first.pk), str(second.pk)]


def test_people_who_left_keep_their_tasks_until_someone_changes_them(team: Team) -> None:
    owner, helper = team.member(), team.member()
    task = team.task(owner, collaborator_ids=(helper.pk,))
    team.archived(owner)
    team.archived(helper)
    client = sign_in(team.manager)
    kept = send(client, "PATCH", _path(task), {"title": "Book two buses"}, version=1)
    assert kept.status_code == 200, kept.content
    assert send(client, "PATCH", _path(task), {"collaborator_ids": []}, version=2).status_code == 200


@pytest.mark.parametrize("left", ["archived", "past their last day"])
def test_a_collaborator_who_left_cannot_become_the_owner(team: Team, left: str) -> None:
    owner, helper = team.member(), team.member()
    task = team.task(owner, collaborator_ids=(helper.pk,))
    if left == "archived":
        team.archived(helper)
    else:
        last_day = organization_date(timezone.now()) - timedelta(days=1)
        members.update_member(
            team.manager, helper.pk, {"active_until": last_day}, expected=match(1), now=timezone.now()
        )
    client = sign_in(team.manager)
    promote = {"owner_id": str(helper.pk), "collaborator_ids": []}
    assert _code(send(client, "PATCH", _path(task), promote, version=1)) == (409, "team_member_unavailable")
    assert (fresh(task).owner_id, fresh(task).version) == (owner.pk, 1)


def test_history_names_an_account_without_a_name_only_to_those_who_administer_accounts(team: Team) -> None:
    task = team.task()
    path = f"/api/v1/{_path(task, '/history')}"

    def named(viewer: AppUser) -> str:
        return str(sign_in(viewer).get(path).json()["items"][0]["actor_name"])

    assert named(person(Role.EVENT_COORDINATOR)) == "Unknown"
    assert named(team.admin) == team.manager.email
    with rls_transaction(SYSTEM_CONTEXT):
        AppUser.objects.filter(pk=team.manager.pk).update(display_name="Wanjiru Example")
    assert named(person(Role.EVENT_COORDINATOR)) == "Wanjiru Example"


def test_a_task_moves_through_its_steps(team: Team) -> None:
    task, client = team.task(), sign_in(team.manager)

    def step(command: str, version: int, reason: str = "") -> Any:
        body = {"command": command, "reason": reason}
        return send(client, "POST", _path(task, "/transition"), body, version=version)

    assert step("START", 1).json()["state"] == "IN_PROGRESS"
    assert step("BLOCK", 2, "  ").status_code == 400
    assert step("BLOCK", 2, REASON).json()["state"] == "BLOCKED"
    assert _code(step("COMPLETE", 3)) == (409, "task_move_refused")
    assert step("START", 3).json()["state"] == "IN_PROGRESS"
    done = step("COMPLETE", 4).json()
    assert (done["state"], done["completed_at"] is not None, done["allowed_commands"]) == ("DONE", True, ["REOPEN"])
    assert _code(send(client, "PATCH", _path(task), {"title": "x"}, version=5)) == (409, "task_closed")
    assert step("REOPEN", 5).status_code == 400
    reopened = step("REOPEN", 5, REASON).json()
    assert (reopened["state"], reopened["completed_at"]) == ("TODO", None)
    pages = [client.get(f"/api/v1/{_path(task, '/history')}?limit=4").json()]
    pages.append(client.get(f"/api/v1/{_path(task, '/history')}?limit=4&cursor={pages[0]['next_cursor']}").json())
    steps = [(item["from_state"], item["to_state"]) for page in pages for item in page["items"]]
    assert steps == [
        ("DONE", "TODO"),
        ("IN_PROGRESS", "DONE"),
        ("BLOCKED", "IN_PROGRESS"),
        ("IN_PROGRESS", "BLOCKED"),
        ("TODO", "IN_PROGRESS"),
        (None, None),
    ]
    assert pages[0]["items"][0]["reason"] == REASON


def test_archiving_and_restoring(team: Team) -> None:
    task, client = team.task(), sign_in(team.manager)
    archived = send(client, "POST", _path(task, "/archive"), {"reason": REASON}, version=1).json()
    assert (archived["archive_reason"], archived["allowed_commands"]) == (REASON, [])
    again = send(client, "POST", _path(task, "/archive"), {"reason": REASON}, version=2)
    assert _code(again) == (409, "task_archived")
    assert _code(send(client, "PATCH", _path(task), {"title": "x"}, version=2)) == (409, "task_archived")
    moved = send(client, "POST", _path(task, "/transition"), {"command": "START"}, version=2)
    assert _code(moved) == (409, "task_archived")
    assert _ids(client) == set()
    assert _ids(client, "archived=true") == {str(task.pk)}
    assert send(client, "POST", _path(task, "/restore"), version=2).json()["archived_at"] is None
    assert _code(send(client, "POST", _path(task, "/restore"), version=3)) == (409, "task_not_archived")


def test_lists_filter_and_page(team: Team) -> None:
    today = organization_date(timezone.now())
    owner = team.member_with_account(person(Role.LEADERSHIP_COORDINATOR))
    late = team.task(owner, title="Late one", due_date=today - timedelta(days=1), event_id=team.event.pk)
    done = team.move(team.task(title="Finished", due_date=today - timedelta(days=1)), TaskCommand.COMPLETE)
    graduate_id = uuid.uuid4()
    other = team.task(
        title="Another", description="Zebra crossing", graduate_id=graduate_id, collaborator_ids=(owner.pk,)
    )
    client = sign_in(team.manager)
    everyone = {str(late.pk), str(done.pk), str(other.pk)}
    assert _ids(client) == everyone
    assert _ids(client, "open_only=true") == {str(late.pk), str(other.pk)}
    assert _ids(client, "overdue=true") == _ids(client, f"event_id={team.event.pk}") == {str(late.pk)}
    assert _ids(client, "state=DONE") == {str(done.pk)}
    assert _ids(client, "search=zebra") == _ids(client, f"graduate_id={graduate_id}") == {str(other.pk)}
    assert _ids(client, f"owner_id={owner.pk}") == {str(late.pk)}
    assert _ids(client, "mine=true") == set()
    assert _ids(sign_in(account_of(owner)), "mine=true") == {str(late.pk), str(other.pk)}
    first = client.get("/api/v1/tasks?sort=title&limit=2").json()
    rest = client.get(f"/api/v1/tasks?sort=title&limit=2&cursor={first['next_cursor']}").json()
    assert [item["title"] for item in first["items"] + rest["items"]] == ["Another", "Finished", "Late one"]


# --- Who may see and move what --------------------------------------------------------------------


@pytest.mark.security_authz
def test_each_person_finds_only_their_part(team: Team) -> None:
    owner = team.member_with_account(person(Role.CONTENT_EDITOR))
    helper = team.member_with_account(person(Role.CONTENT_EDITOR))
    general = team.task(owner)
    in_event = team.task(helper, event_id=team.event.pk)
    in_session = team.task(event_id=team.event.pk, session_id=team.session.pk, collaborator_ids=(owner.pk,))
    archived = team.task(owner, event_id=team.event.pk)
    send(sign_in(team.manager), "POST", _path(archived, "/archive"), {"reason": REASON}, version=1)
    everything = {str(task.pk) for task in (general, in_event, in_session)}
    for user, seen in (
        (person(Role.MISSION_TEAM_MEMBER), everything),
        (scoped(Role.EVENT_COORDINATOR, team.event), {str(in_event.pk)}),
        (
            scoped(Role.EVENT_COORDINATOR, team.event, include_descendants=True),
            {str(in_event.pk), str(in_session.pk)},
        ),
        (scoped(Role.RETREAT_COORDINATOR, team.session), {str(in_session.pk)}),
        (scoped(Role.MISSION_TEAM_MEMBER, team.event), {str(in_event.pk)}),
        (scoped(Role.EVENT_COORDINATOR, team.other_event), set()),
        (account_of(owner), {str(general.pk), str(in_session.pk)}),
        (account_of(helper), {str(in_event.pk)}),
        (person(Role.CONTENT_EDITOR), set()),
    ):
        client = sign_in(user)
        assert _ids(client) == seen, user.email
        for task in (general, in_event, in_session):
            expected = 200 if str(task.pk) in seen else 404
            assert client.get(f"/api/v1/{_path(task)}").status_code == expected
            assert client.get(f"/api/v1/{_path(task, '/history')}").status_code == expected
    # Archived work stays with whoever runs it.
    assert _ids(sign_in(scoped(Role.EVENT_COORDINATOR, team.event)), "archived=true") == {str(archived.pk)}
    assert _ids(sign_in(scoped(Role.MISSION_TEAM_MEMBER, team.event)), "archived=true") == set()
    assert _ids(sign_in(account_of(owner)), "archived=true") == set()


@pytest.mark.security_authz
def test_a_task_never_leaves_an_event_for_one_the_caller_does_not_run(team: Team) -> None:
    here, there = team.task(event_id=team.event.pk), team.task(event_id=team.other_event.pk)
    client = sign_in(scoped(Role.EVENT_COORDINATOR, team.event, include_descendants=True))
    for place in ({"event_id": str(team.other_event.pk)}, {"event_id": None}):
        assert send(client, "PATCH", _path(here), place, version=1).status_code == 403
    assert send(client, "PATCH", _path(there), {"event_id": str(team.event.pk)}, version=1).status_code == 404
    assert send(client, "PATCH", _path(here), {"session_id": str(team.session.pk)}, version=1).status_code == 200
    # Naming their own event beside someone else's session gives them nothing.
    foreign = {"title": "Plan", "owner_id": str(team.member().pk), "event_id": str(team.other_event.pk)}
    assert send(client, "POST", "tasks", foreign).status_code == 403


@pytest.mark.security_authz
def test_access_to_one_session_is_enough_to_add_its_tasks(team: Team) -> None:
    owner = team.member()
    client = sign_in(scoped(Role.RETREAT_COORDINATOR, team.session))
    offered = client.get("/api/v1/team-members?sort=name&limit=50").json()["items"]
    assert str(owner.pk) in {member["id"] for member in offered}
    whole_event = {"title": "Set out the chairs", "owner_id": str(owner.pk), "event_id": str(team.event.pk)}
    made = send(client, "POST", "tasks", {**whole_event, "session_id": str(team.session.pk)})
    assert made.status_code == 201, made.content
    assert _ids(client) == {made.json()["id"]}
    assert send(client, "POST", "tasks", whole_event).status_code == 403
    duty = {"member_id": str(owner.pk), "duty": "TRANSPORT", "scope_type": "EVENT", "scope_id": str(team.event.pk)}
    assert send(client, "POST", "duties", duty).status_code == 403


@pytest.mark.security_authz
def test_people_on_a_task_move_it_along_and_change_nothing_else(team: Team) -> None:
    owner = team.member_with_account(person(Role.CONTENT_EDITOR), on_leave=True)
    helper = team.member_with_account(person(Role.CONTENT_EDITOR))
    task = team.task(owner, collaborator_ids=(helper.pk,))

    def step(user: AppUser, command: str, version: int) -> Any:
        body = {"command": command, "reason": REASON}
        return send(sign_in(user), "POST", _path(task, "/transition"), body, version=version)

    assert step(account_of(owner), "START", 1).json()["allowed_commands"] == ["BLOCK", "COMPLETE"]
    assert step(account_of(helper), "BLOCK", 2).status_code == 200
    assert step(account_of(owner), "CANCEL", 3).status_code == 403
    # A colleague who can see the task but is not on it.
    assert step(person(Role.MISSION_TEAM_MEMBER), "START", 3).status_code == 403
    client = sign_in(account_of(owner))
    assert send(client, "PATCH", _path(task), {"title": "x"}, version=3).status_code == 403
    assert send(client, "POST", _path(task, "/archive"), {"reason": REASON}, version=3).status_code == 403
    with rls_transaction(SYSTEM_CONTEXT):
        started = AuditEvent.objects.get(action="team.task.start")
    assert (started.actor_role, started.policy_id) == ("Content editor", PARTICIPANT_POLICY)


@pytest.mark.security_authz
def test_someone_without_a_live_role_moves_nothing(team: Team) -> None:
    account = person()
    ended = timezone.now() - timedelta(days=1)
    grant(account, Role.CONTENT_EDITOR, valid_from=ended - timedelta(days=1), valid_until=ended)
    owner = team.member_with_account(AppUser.objects.get(pk=account.pk))
    task = team.task(owner)
    client = sign_in(account_of(owner))
    refused = send(client, "POST", _path(task, "/transition"), {"command": "START"}, version=1)
    assert _code(refused) == (400, "active_compartment_required")
    assert _code(client.get(f"/api/v1/{_path(task)}")) == (400, "active_compartment_required")
    assert fresh(task).state == "TODO"


@pytest.mark.security_authz
def test_the_last_day_on_the_team_ends_a_persons_part(team: Team) -> None:
    today = organization_date(timezone.now())
    owner = team.member_with_account(person(Role.CONTENT_EDITOR), active_until=today)
    task = team.task(owner)
    last_day = {"active_until": str(today - timedelta(days=1))}
    path = f"team-members/{owner.pk}"
    assert send(sign_in(team.manager), "PATCH", path, last_day, version=owner.version).status_code == 200
    refused = send(sign_in(account_of(owner)), "POST", _path(task, "/transition"), {"command": "START"}, version=1)
    assert refused.status_code == 403

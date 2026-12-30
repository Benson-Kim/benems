from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from django.utils import timezone

from apps.identity.domain.policy import RULES, Action
from apps.identity.domain.roles import Role
from apps.identity.models import AppUser
from apps.platform.models import AuditEvent, OutboxMessage
from apps.platform.services import sensitive_reads
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.retention.services.legal_holds import place_hold
from apps.teams.domain.enums import DutyScopeType, TaskCommand
from apps.teams.domain.enums import TeamVolunteerRole as V
from apps.teams.domain.rules import organization_date
from apps.teams.models import TeamMember
from tests.conftest import change_account, sign_in
from tests.people import holder_of, new_school, staff
from tests.teams.support import REASON, Team, account_of, fresh, person, scoped, send

pytestmark = pytest.mark.django_db


def _path(member: TeamMember, step: str = "") -> str:
    return f"team-members/{member.pk}{step}"


def _code(response: Any) -> tuple[int, str]:
    return response.status_code, response.json()["error"]["code"]


def test_a_member_is_added_read_and_changed(team: Team) -> None:
    client = sign_in(team.manager)
    body = {"name": "  Amina   Otieno ", "county": "Meru", "since": "2025-01-10", "volunteer_roles": ["Mentor"]}
    made = send(client, "POST", "team-members", body)
    assert made.status_code == 201, made.content
    member = made.json()
    assert (made["ETag"], member["name"], member["status"]) == ('"1"', "Amina Otieno", "Active")
    assert (member["has_login"], member["volunteer_roles"]) == (False, ["Mentor"])

    path = f"team-members/{member['id']}"
    changed = send(client, "PATCH", path, {"on_leave": True, "volunteer_roles": ["Tutor"], "since": None}, version=1)
    assert changed.status_code == 200, changed.content
    after = changed.json()
    assert (after["status"], after["volunteer_roles"], after["since"]) == ("On Leave", ["Tutor"], None)
    # What the request left out is as it was.
    assert (after["name"], after["county"], after["version"]) == ("Amina Otieno", "Meru", 2)
    assert client.get(f"/api/v1/{path}").json() == after


def test_a_change_needs_the_version_it_was_made_from(team: Team) -> None:
    member, client = team.member(), sign_in(team.manager)
    assert _code(send(client, "PATCH", _path(member), {"county": "Meru"})) == (428, "precondition_required")
    assert send(client, "PATCH", _path(member), {"county": "Meru"}, version=1).status_code == 200
    assert _code(send(client, "PATCH", _path(member), {"county": "Embu"}, version=1)) == (412, "precondition_failed")
    assert fresh(member).county == "Meru"


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"name": None},
        {"name": "Amina"},
        {"volunteer_roles": ["Driver"]},
        {"user_id": str(uuid.uuid4())},
        {"version": 9},
        {"since": "2026-02-01", "active_until": "2026-01-01"},
    ],
)
def test_a_change_that_makes_no_sense_is_refused(team: Team, body: dict[str, object]) -> None:
    member = team.member()
    assert send(sign_in(team.manager), "PATCH", _path(member), body, version=1).status_code == 400
    assert fresh(member).version == 1


def test_two_current_members_never_share_a_name(team: Team) -> None:
    client = sign_in(team.manager)
    first = team.member("Amina Otieno")
    same = {"name": "AMINA  otieno"}
    assert _code(send(client, "POST", "team-members", same)) == (409, "team_member_name_taken")
    other = team.member("Brenda Otieno")
    assert _code(send(client, "PATCH", _path(other), same, version=1)) == (409, "team_member_name_taken")
    archived = team.archived(first)
    assert send(client, "PATCH", _path(other), same, version=1).status_code == 200
    restored = send(client, "POST", _path(first, "/restore"), version=archived.version)
    assert _code(restored) == (409, "team_member_name_taken")


def test_a_graduate_is_one_member_at_most(team: Team) -> None:
    graduate_id = uuid.uuid4()
    team.member(graduate_id=graduate_id)
    body = {"name": "Someone Else", "graduate_id": str(graduate_id)}
    assert _code(send(sign_in(team.manager), "POST", "team-members", body)) == (409, "team_member_graduate_taken")


def test_archiving_and_restoring(team: Team) -> None:
    member, client = team.member(), sign_in(team.manager)
    team.duty(member)
    assert send(client, "POST", _path(member, "/archive"), {"reason": " "}, version=1).status_code == 400
    archived = send(client, "POST", _path(member, "/archive"), {"reason": REASON}, version=1).json()
    assert (archived["status"], archived["archive_reason"], archived["current_duties"]) == ("Inactive", REASON, 1)
    refused = send(client, "PATCH", _path(member), {"county": "Meru"}, version=2)
    assert _code(refused) == (409, "team_member_archived")
    listed = client.get("/api/v1/team-members").json()["items"]
    assert str(member.pk) not in {item["id"] for item in listed}
    hidden = client.get("/api/v1/team-members?archived=true").json()["items"]
    assert [item["id"] for item in hidden] == [str(member.pk)]
    restored = send(client, "POST", _path(member, "/restore"), version=2).json()
    assert (restored["status"], restored["archive_reason"], restored["version"]) == ("Active", "", 3)


def test_lists_filter_sort_and_page(team: Team) -> None:
    today = organization_date(timezone.now())
    team.member("Dora Zebra", county="Meru")
    team.member("Anna Apple", on_leave=True, volunteer_roles=(V.MENTOR,))
    team.member("Cleo Bear", active_until=today - timedelta(days=1))
    team.member("Bea Cat", active_until=today, volunteer_roles=(V.CASE_OWNER, V.TUTOR))
    client = sign_in(team.manager)

    def names(query: str = "") -> list[str]:
        response = client.get(f"/api/v1/team-members?{query}")
        assert response.status_code == 200, response.content
        return [item["name"] for item in response.json()["items"]]

    assert names() == ["Anna Apple", "Bea Cat", "Cleo Bear", "Dora Zebra"]
    assert names("sort=-name")[0] == "Dora Zebra"
    assert names("status=Active") == ["Bea Cat", "Dora Zebra"]
    assert names("status=On%20Leave") == ["Anna Apple"]
    assert names("status=Inactive") == ["Cleo Bear"]
    assert names("volunteers_only=true") == ["Anna Apple", "Bea Cat"]
    assert names("volunteer_role=Tutor") == ["Bea Cat"]
    assert names("search=MERU") == names("search=zebra") == ["Dora Zebra"]
    first = client.get("/api/v1/team-members?limit=3").json()
    second = client.get(f"/api/v1/team-members?limit=3&cursor={first['next_cursor']}").json()
    assert [item["name"] for item in second["items"]] == ["Dora Zebra"]
    assert second["next_cursor"] is None
    # A cursor belongs to the list, the filters and the person it was made for.
    assert client.get(f"/api/v1/team-members?status=Active&cursor={first['next_cursor']}").status_code == 400
    stolen = sign_in(team.admin).get(f"/api/v1/team-members?limit=3&cursor={first['next_cursor']}")
    assert stolen.status_code == 400


def test_only_team_staff_open_the_list_and_only_across_the_organization_change_it(team: Team) -> None:
    member = team.member()
    outsider = sign_in(person(Role.CONTENT_EDITOR))
    for path in ("team-members", _path(member), "team-summary"):
        assert outsider.get(f"/api/v1/{path}").status_code == 403
    coordinator = sign_in(scoped(Role.EVENT_COORDINATOR, team.event))
    assert coordinator.get(f"/api/v1/{_path(member)}").status_code == 200
    assert send(coordinator, "POST", "team-members", {"name": "New Person"}).status_code == 403
    assert send(coordinator, "PATCH", _path(member), {"county": "Meru"}, version=1).status_code == 403
    archived = team.archived(member)
    assert coordinator.get(f"/api/v1/{_path(archived)}").status_code == 404
    assert coordinator.get("/api/v1/team-members?archived=true").json()["items"] == []


# --- Accounts -------------------------------------------------------------------------------------


def test_linking_an_account(team: Team) -> None:
    member, account, admin = team.member(), person(Role.MISSION_TEAM_MEMBER), sign_in(team.admin)
    body = {"user_id": str(account.pk)}
    linked = send(admin, "POST", _path(member, "/account-link"), body, version=1)
    assert linked.status_code == 200, linked.content
    assert (linked.json()["user_id"], linked.json()["has_login"]) == (str(account.pk), True)
    own = sign_in(account).get("/api/v1/team-members/me").json()["member"]
    # The person learns nothing about account administration, not even their own link.
    assert (own["id"], own["has_login"], own["user_id"]) == (str(member.pk), True, None)

    taken = send(admin, "POST", _path(team.member(), "/account-link"), body, version=1)
    assert _code(taken) == (409, "team_member_account")
    again = send(admin, "POST", _path(member, "/account-link"), {"user_id": str(person().pk)}, version=2)
    assert _code(again) == (409, "team_member_account")
    unlinked = send(admin, "DELETE", _path(member, "/account-link"), version=2)
    assert (unlinked.json()["has_login"], unlinked.json()["version"]) == (False, 3)
    assert sign_in(account).get("/api/v1/team-members/me").json() == {"member": None}
    assert _code(send(admin, "DELETE", _path(member, "/account-link"), version=3)) == (409, "team_member_account")


def _named_by_a_duty(team: Team, member: TeamMember) -> None:
    team.duty(member)


def _hand_over(team: Team, giver: TeamMember, taker: TeamMember) -> None:
    body = {"to_member_id": str(taker.pk), "until_date": "2030-01-01"}
    done = send(sign_in(team.manager), "POST", f"duties/{team.duty(giver).pk}/handover", body, version=1)
    assert done.status_code == 200, done.content


def _named_by_an_archived_task(team: Team, member: TeamMember) -> None:
    done = send(sign_in(team.manager), "POST", f"tasks/{team.task(member).pk}/archive", {"reason": REASON}, version=1)
    assert done.status_code == 200, done.content


def _named_by_history_alone(team: Team, member: TeamMember) -> None:
    body = {"owner_id": str(team.member().pk)}
    done = send(sign_in(team.manager), "PATCH", f"tasks/{team.task(member).pk}", body, version=1)
    assert done.status_code == 200, done.content


NAMED: dict[str, Callable[[Team, TeamMember], object]] = {
    "duty": _named_by_a_duty,
    "duty handed over": lambda team, member: _hand_over(team, member, team.member()),
    "duty received": lambda team, member: _hand_over(team, team.member(), member),
    "open task": lambda team, member: team.task(member),
    "finished task": lambda team, member: team.move(team.task(member), TaskCommand.COMPLETE),
    "cancelled task": lambda team, member: team.move(team.task(member), TaskCommand.CANCEL),
    "archived task": _named_by_an_archived_task,
    "collaborator": lambda team, member: team.task(collaborator_ids=(member.pk,)),
    "former owner": _named_by_history_alone,
}


@pytest.mark.security_authz
@pytest.mark.parametrize("name", NAMED)
def test_a_member_named_in_records_never_changes_accounts(team: Team, name: str) -> None:
    member, account, admin = team.member(), person(), sign_in(team.admin)
    path, own, other = _path(member, "/account-link"), {"user_id": account.pk}, {"user_id": person().pk}
    NAMED[name](team, member)
    assert send(admin, "POST", path, own, version=1).status_code == 200
    assert _code(send(admin, "POST", path, other, version=2)) == (409, "team_member_account")
    assert send(admin, "DELETE", path, version=2).status_code == 200
    refused = send(admin, "POST", path, other, version=3)
    assert _code(refused) == (409, "team_member_account")
    assert "add a new team member" in refused.json()["error"]["message"]
    assert fresh(member).user_id is None
    assert send(admin, "POST", path, own, version=3).status_code == 200


def test_a_wrong_link_is_corrected_while_nothing_names_the_member(team: Team) -> None:
    member, admin = team.member(volunteer_roles=(V.MENTOR,)), sign_in(team.admin)
    path, right = _path(member, "/account-link"), person()
    assert send(admin, "POST", path, {"user_id": person().pk}, version=1).status_code == 200
    assert send(admin, "DELETE", path, version=2).status_code == 200
    team.task(member)
    assert send(admin, "POST", path, {"user_id": right.pk}, version=3).status_code == 200
    assert (fresh(member).user_id, fresh(member).last_user_id) == (right.pk, right.pk)


@pytest.mark.security_authz
def test_linking_needs_an_access_administrator_who_confirmed_just_now(team: Team) -> None:
    member, body = team.member(), {"user_id": str(person().pk)}
    path = _path(member, "/account-link")
    assert send(sign_in(team.manager), "POST", path, body, version=1).status_code == 403
    stale = sign_in(person(Role.ACCESS_ADMINISTRATOR), step_up=False)
    assert _code(send(stale, "POST", path, body, version=1)) == (403, "step_up_required")
    assert fresh(member).user_id is None


@pytest.mark.parametrize("state", [{"is_active": False}, {"recovery_pending": True}, {"deactivated_at": "now"}])
def test_an_account_that_cannot_sign_in_is_not_linked(team: Team, state: dict[str, Any]) -> None:
    account, member = person(), team.member()
    change_account(account, **{name: timezone.now() if value == "now" else value for name, value in state.items()})
    response = send(
        sign_in(team.admin), "POST", _path(member, "/account-link"), {"user_id": str(account.pk)}, version=1
    )
    assert _code(response) == (409, "team_member_account")


@pytest.mark.security_authz
def test_only_account_administrators_learn_which_account(team: Team) -> None:
    member = team.member_with_account()
    for role, shown in (
        (Role.EVENT_COORDINATOR, False),
        (Role.RETREAT_COORDINATOR, False),
        (Role.ACCESS_ADMINISTRATOR, True),
        (Role.LEADERSHIP_COORDINATOR, True),
    ):
        client = sign_in(person(role))
        for found in (
            client.get(f"/api/v1/{_path(member)}").json(),
            client.get("/api/v1/team-members").json()["items"][0],
        ):
            assert (found["has_login"], found["user_id"] is not None) == (True, shown), role
    coordinator = person(Role.EVENT_COORDINATOR)
    changed = send(sign_in(coordinator), "PATCH", _path(member), {"county": "Meru"}, version=member.version)
    assert changed.json()["user_id"] is None


# --- Deleting -------------------------------------------------------------------------------------


def _delete(admin: AppUser, member: TeamMember) -> Any:
    return send(sign_in(admin), "DELETE", _path(member), version=fresh(member).version)


def test_a_record_added_by_mistake_can_be_deleted(team: Team) -> None:
    member = team.member(volunteer_roles=(V.MENTOR,))
    assert _code(_delete(team.admin, member)) == (409, "team_member_not_archived")
    member = team.archived(member)
    assert send(sign_in(team.admin), "DELETE", _path(member)).status_code == 428
    gone = _delete(team.admin, member)
    assert (gone.status_code, gone.content) == (204, b"")
    assert sign_in(team.admin).get(f"/api/v1/{_path(member)}").status_code == 404


def test_deleting_is_for_a_system_admin_who_confirmed_just_now(team: Team) -> None:
    member = team.archived()
    assert _delete(team.manager, member).status_code == 403
    stale = send(sign_in(team.admin, step_up=False), "DELETE", _path(member), version=member.version)
    assert _code(stale) == (403, "step_up_required")


def test_a_member_with_an_account_a_hold_or_work_is_kept(team: Team) -> None:
    linked = team.archived(team.member_with_account())
    assert _code(_delete(team.admin, linked)) == (409, "team_member_account")

    held = team.archived()
    place_hold(team.admin, "team_member", held.pk, REASON, now=timezone.now())
    assert _code(_delete(team.admin, held)) == (409, "team_member_on_hold")

    giver, taker = team.member(), team.member()
    team.duty(giver)
    owner, helper = team.member(), team.member()
    task = team.task(owner, collaborator_ids=(helper.pk,))
    for busy in (giver, owner, helper):
        assert _code(_delete(team.admin, team.archived(busy))) == (409, "team_member_in_use")
    # Someone whose task has gone to another person is still named in its history.
    send(sign_in(team.manager), "PATCH", f"tasks/{task.pk}", {"owner_id": str(taker.pk)}, version=1)
    assert _code(_delete(team.admin, owner)) == (409, "team_member_in_use")


# --- Summary, reading budget and records of what was done ------------------------------------------


def test_the_summary_counts_what_the_caller_may_see(team: Team) -> None:
    today = organization_date(timezone.now())
    owner = team.member(volunteer_roles=(V.CASE_OWNER,))
    team.member(on_leave=True, volunteer_roles=(V.MENTOR,))
    team.member(active_until=today - timedelta(days=1))
    team.archived()
    team.duty(owner, scope_type=DutyScopeType.EVENT, scope_id=team.event.pk)
    team.duty(owner, until_date=today - timedelta(days=1))
    team.task(owner, due_date=today - timedelta(days=1))
    team.task(owner, event_id=team.event.pk)
    counts = sign_in(team.manager).get("/api/v1/team-summary").json()
    assert counts["members"] == {"active": 1, "on_leave": 1, "inactive": 1, "without_login": 2}
    assert counts["volunteers"] == {"total": 2, "active": 1, "on_leave": 1, "case_owners": 1}
    assert counts["current_duties"] == 1
    assert counts["tasks"] == {"total": 2, "open": 2, "blocked": 0, "overdue": 1}
    scoped_counts = sign_in(scoped(Role.EVENT_COORDINATOR, team.event)).get("/api/v1/team-summary").json()
    assert (scoped_counts["current_duties"], scoped_counts["tasks"]["total"]) == (1, 1)
    elsewhere = sign_in(scoped(Role.EVENT_COORDINATOR, team.other_event)).get("/api/v1/team-summary").json()
    assert (elsewhere["current_duties"], elsewhere["tasks"]["total"]) == (0, 0)


@pytest.mark.parametrize(
    "role",
    [Role.SYSTEM_ADMIN, Role.LEADERSHIP_COORDINATOR, Role.RECORDS_STEWARD, Role.SCHOLARSHIP_COORDINATOR],
)
def test_whoever_edits_students_reads_the_names_of_case_owners(team: Team, role: Role) -> None:
    today = organization_date(timezone.now())
    team.member("Bea Owner", volunteer_roles=(V.CASE_OWNER, V.TUTOR))
    team.member("Asha Owner", volunteer_roles=(V.CASE_OWNER,))
    team.member("Only Mentor", volunteer_roles=(V.MENTOR,))
    team.member("On Leave", on_leave=True, volunteer_roles=(V.CASE_OWNER,))
    team.member("Has Left", active_until=today - timedelta(days=1), volunteer_roles=(V.CASE_OWNER,))
    team.archived(team.member("In Archive", volunteer_roles=(V.CASE_OWNER,)))
    answer = sign_in(person(role)).get("/api/v1/case-owners")
    assert (answer.status_code, answer.json()) == (200, {"names": ["Asha Owner", "Bea Owner"]})


def test_an_editor_of_one_school_reads_the_names_of_case_owners(team: Team) -> None:
    team.member("Asha Owner", volunteer_roles=(V.CASE_OWNER,))
    client = sign_in(staff(Role.RECORDS_STEWARD, new_school()))
    answer = client.get("/api/v1/case-owners")
    assert (answer.status_code, answer.json()) == (200, {"names": ["Asha Owner"]})
    assert client.get("/api/v1/team-members").status_code == 403


@pytest.mark.parametrize("role", sorted(set(Role) - RULES[Action.BENEFICIARY_EDIT].roles))
def test_nobody_else_reads_the_names_of_case_owners(team: Team, role: Role) -> None:
    team.member("Asha Owner", volunteer_roles=(V.CASE_OWNER,))
    answer = sign_in(holder_of(role)).get("/api/v1/case-owners")
    assert answer.status_code == 403
    assert "Asha" not in answer.content.decode()


def test_reading_members_uses_the_budget_and_counting_them_does_not(team: Team) -> None:
    member = team.member_with_account()
    account = account_of(member)
    client, own = sign_in(team.manager), sign_in(account)
    seen: list[sensitive_reads.SensitiveRead] = []
    previous = sensitive_reads.register_sensitive_read_guard(seen.append)
    try:
        client.get("/api/v1/team-summary")
        own.get("/api/v1/team-members/me")
        assert seen == []
        client.get("/api/v1/team-members")
        client.get(f"/api/v1/{_path(member)}")
    finally:
        sensitive_reads.register_sensitive_read_guard(previous)
    assert [(read.resource_type, read.record_ids) for read in seen] == [("team_member", (str(member.pk),))] * 2


def test_the_audit_log_and_the_outbox_name_nobody(team: Team) -> None:
    member = team.member("Amina Otieno", county="Tharaka")
    team.task(member, title="Call the family", description="About Zawadi")
    team.archived(member)
    with rls_transaction(SYSTEM_CONTEXT):
        events = list(AuditEvent.objects.filter(action__startswith="team.").order_by("sequence"))
        written = str([(event.action, event.metadata, event.resource_id) for event in events])
        written += str(list(OutboxMessage.objects.values_list("payload", flat=True)))
    assert [event.action for event in events] == ["team.member.create", "team.task.create", "team.member.archive"]
    assert {event.policy_id for event in events} == {"pol.team.manage.v2"}
    for private in ("Amina", "Otieno", "Tharaka", "family", "Zawadi", REASON):
        assert private not in written

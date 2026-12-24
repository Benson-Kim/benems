from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

import pytest
from django.utils import timezone

from apps.identity.domain.roles import Role
from apps.teams.domain.enums import DutyScopeType
from apps.teams.domain.rules import organization_date
from apps.teams.models import DutyAssignment
from tests.conftest import sign_in
from tests.teams.support import Team, account_of, fresh, person, scoped, send

pytestmark = pytest.mark.django_db


def _path(duty: DutyAssignment, step: str = "") -> str:
    return f"duties/{duty.pk}{step}"


def _code(response: Any) -> tuple[int, str]:
    return response.status_code, response.json()["error"]["code"]


def test_a_duty_is_given_read_and_changed(team: Team) -> None:
    member, client = team.member("Amina Otieno"), sign_in(team.manager)
    body = {
        "member_id": str(member.pk),
        "duty": "TRANSPORT",
        "scope_type": "EVENT",
        "scope_id": str(team.event.pk),
        "from_date": "2026-01-01",
    }
    made = send(client, "POST", "duties", body)
    assert made.status_code == 201, made.content
    duty = made.json()
    assert (duty["member_name"], duty["scope_name"], duty["can_manage"]) == ("Amina Otieno", team.event.name, True)
    path = f"duties/{duty['id']}"
    changed = send(client, "PATCH", path, {"until_date": "2026-02-01"}, version=1)
    assert changed.status_code == 200, changed.content
    assert (changed.json()["period"], changed.json()["from_date"], changed["ETag"]) == ("PAST", "2026-01-01", '"2"')
    assert client.get(f"/api/v1/{path}").json() == changed.json()
    assert _code(send(client, "PATCH", path, {"until_date": None}, version=1)) == (412, "precondition_failed")
    assert _code(send(client, "PATCH", path, {"until_date": None})) == (428, "precondition_required")


def test_a_duty_goes_to_a_current_member_in_a_registered_place(team: Team) -> None:
    client, member = sign_in(team.manager), team.member()

    def give(**changes: object) -> Any:
        return send(client, "POST", "duties", {"member_id": str(member.pk), "duty": "PSS"} | changes)

    ended = team.member(active_until=organization_date(timezone.now()) - timedelta(days=1))
    for gone in (team.archived(), ended):
        assert _code(give(member_id=str(gone.pk))) == (409, "team_member_unavailable")
    assert give(member_id=str(uuid.uuid4())).status_code == 404
    for place in (
        {"scope_type": "EVENT"},
        {"scope_id": str(team.event.pk)},
        {"scope_type": "EVENT", "scope_id": str(uuid.uuid4())},
        {"scope_type": "SCHOOL", "scope_id": str(team.event.pk)},
        {"from_date": "2026-02-01", "until_date": "2026-01-01"},
        {"duty": "COOKING"},
    ):
        assert give(**place).status_code == 400, place


def test_lists_filter_and_page(team: Team) -> None:
    today = organization_date(timezone.now())
    member = team.member()
    past = team.duty(member, until_date=today - timedelta(days=1))
    current = team.duty(scope_type=DutyScopeType.SCHOOL, scope_id=team.school.pk)
    upcoming = team.duty(member, from_date=today + timedelta(days=1))
    client = sign_in(team.manager)

    def ids(query: str = "") -> list[str]:
        response = client.get(f"/api/v1/duties?{query}")
        assert response.status_code == 200, response.content
        return [item["id"] for item in response.json()["items"]]

    assert ids() == [str(upcoming.pk), str(current.pk), str(past.pk)]
    assert ids("period=PAST") == [str(past.pk)]
    assert ids("period=CURRENT") == [str(current.pk)]
    assert ids("period=UPCOMING") == [str(upcoming.pk)]
    assert ids(f"member_id={member.pk}") == [str(upcoming.pk), str(past.pk)]
    assert ids(f"scope_type=SCHOOL&scope_id={team.school.pk}") == [str(current.pk)]
    assert ids("duty=PSS") == []
    first = client.get("/api/v1/duties?limit=2").json()
    assert client.get(f"/api/v1/duties?limit=2&cursor={first['next_cursor']}").json()["items"][0]["id"] == str(past.pk)


@pytest.mark.security_authz
def test_a_coordinator_of_one_event_runs_only_its_duties(team: Team) -> None:
    here = team.duty(scope_type=DutyScopeType.EVENT, scope_id=team.event.pk)
    there = team.duty(scope_type=DutyScopeType.EVENT, scope_id=team.other_event.pk)
    everywhere = team.duty()
    client = sign_in(scoped(Role.EVENT_COORDINATOR, team.event))
    assert [item["id"] for item in client.get("/api/v1/duties").json()["items"]] == [str(here.pk)]
    for hidden in (there, everywhere):
        assert client.get(f"/api/v1/{_path(hidden)}").status_code == 404
        assert send(client, "PATCH", _path(hidden), {"until_date": None}, version=1).status_code == 404
    # A duty never leaves their event for a place they do not run, nor the other way round.
    for place in (
        {"scope_id": str(team.other_event.pk)},
        {"scope_type": "ORGANIZATION", "scope_id": None},
        {"scope_type": "SCHOOL", "scope_id": str(team.school.pk)},
    ):
        assert send(client, "PATCH", _path(here), place, version=1).status_code == 403, place
    new = {"member_id": str(team.member().pk), "duty": "PSS"}
    assert send(client, "POST", "duties", new).status_code == 403
    placed = new | {"scope_type": "EVENT", "scope_id": str(team.event.pk)}
    assert send(client, "POST", "duties", placed).status_code == 201
    assert (fresh(here).version, fresh(here).scope_id) == (1, team.event.pk)


@pytest.mark.security_authz
def test_a_member_sees_their_own_duties_and_changes_none(team: Team) -> None:
    member = team.member_with_account()
    mine, _ = team.duty(member), team.duty()
    client = sign_in(account_of(member))
    listed = client.get("/api/v1/duties").json()["items"]
    assert [(item["id"], item["can_manage"]) for item in listed] == [(str(mine.pk), False)]
    assert send(client, "PATCH", _path(mine), {"until_date": None}, version=1).status_code == 403
    assert sign_in(person(Role.CONTENT_EDITOR)).get("/api/v1/duties").json()["items"] == []


def test_handing_over_ends_one_duty_and_starts_the_next(team: Team) -> None:
    giver, taker = team.member("Amina Otieno"), team.member("Brian Kamau")
    duty = team.duty(giver, scope_type=DutyScopeType.EVENT, scope_id=team.event.pk)
    client = sign_in(team.manager)
    last = organization_date(timezone.now())
    body = {"to_member_id": str(taker.pk), "until_date": last}
    done = send(client, "POST", _path(duty, "/handover"), body, version=1)
    assert done.status_code == 200, done.content
    old, new = done.json()["handed_over"], done.json()["next_duty"]
    assert (old["until_date"], old["handover_to_member_name"], done["ETag"]) == (str(last), "Brian Kamau", '"2"')
    assert (new["member_name"], new["from_date"], new["until_date"]) == (
        "Brian Kamau",
        str(last + timedelta(days=1)),
        None,
    )
    assert (new["duty"], new["scope_id"]) == (old["duty"], old["scope_id"])
    for step, change in (("", {"until_date": None}), ("/handover", body)):
        method = "PATCH" if step == "" else "POST"
        assert _code(send(client, method, _path(duty, step), change, version=2)) == (409, "duty_handed_over")


def test_a_handover_needs_another_member_who_is_there(team: Team) -> None:
    giver = team.member()
    today = organization_date(timezone.now())
    duty = team.duty(giver, from_date=today)
    client = sign_in(team.manager)

    def hand(to: uuid.UUID, last: object = today) -> Any:
        body = {"to_member_id": str(to), "until_date": last}
        return send(client, "POST", _path(duty, "/handover"), body, version=1)

    assert hand(giver.pk).status_code == 400
    assert hand(team.member().pk, today - timedelta(days=1)).status_code == 400
    assert _code(hand(team.archived().pk)) == (409, "team_member_unavailable")
    # Their last day would be the day before the duty starts.
    assert _code(hand(team.member(active_until=today).pk)) == (409, "team_member_unavailable")
    assert fresh(duty).version == 1

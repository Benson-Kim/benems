"""Committees, sharing, the shared calendar and coming of age, the way a client reaches them."""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from django.test import Client
from django.utils import timezone

from apps.beneficiaries.domain.majority import CONSENT_POLICY_VERSION, ConsentPurpose
from apps.beneficiaries.services.majority_transition import queue_majority_transitions
from apps.identity.domain.roles import Role
from apps.identity.models import AppUser, RoleGrant
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.workspaces.domain.offices import Office
from tests.conftest import choose, grant
from tests.people import new_account, new_beneficiary, new_graduate, new_school, send, signed_in, staff
from tests.test_retried_writes import COMMITTEES, Twice, retried_routes, stored
from tests.workspaces.support import (
    Team,
    administrator,
    committee,
    compartment_member,
    current,
    custodians,
    motion,
    seat,
    share,
    vote,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("application_role"), pytest.mark.security_authz]
REMARK = "Lives with an aunt"
API = "/api/v1"


def _at(days: int, hours: int = 0) -> str:
    return (timezone.now() + timedelta(days=days, hours=hours)).isoformat()


def _case_id(client: Client, kh_code: str) -> str:
    [found] = [
        row["id"] for row in client.get(f"{API}/majority-transitions").json()["items"] if row["kh_code"] == kh_code
    ]
    return str(found)


def test_every_write_answers_a_retry_the_same_and_stores_only_an_id() -> None:
    everyone = [*_committee_work(), *_sharing(), *_coming_of_age(), *_appointments()]
    assert set.union(*(person.used for person in everyone)) == {
        *retried_routes(COMMITTEES),
        "beneficiary-contacts:POST",
    }
    bodies = stored()
    assert len(bodies) > 25
    # Planned contacts answer with a count, and everything else keeps the id alone.
    assert [body for body in bodies if set(body) != {"id"}] == [{"recorded": 1}]


def _committee_work() -> list[Twice]:
    office = Twice(signed_in(administrator()))
    made = office(
        "workspaces",
        {"code": "AUDIT", "slug": "audit", "name": "Audit committee", "governance_kind": "standing_committee"},
    )
    place = f"workspaces/{made['id']}"
    chair, other = new_account("Chair"), new_account("Member")
    office(f"{place}/members", {"user_id": str(chair.pk), "office": "chair"})
    lead = Twice(signed_in(current(chair)))
    taken = lead(f"{place}/members", {"user_id": str(other.pk), "office": "member", "note": REMARK})
    item = lead(f"{place}/motions", {"title": "Adopt the plan", "body": REMARK})
    lead(f"{place}/motions/{item['id']}/votes", {"choice": "for"})
    guest = new_account("Guest")
    pin = {"user_id": str(guest.pk), "resource_type": "committee_motion", "resource_id": item["id"]}
    lead(f"{place}/guests/{lead(f'{place}/guests', pin)['id']}/revoke", {})
    lead(f"{place}/motions/{item['id']}/finalize", {"outcome": "withdraw"}, version=1)
    second = lead(f"{place}/motions", {"title": "Adopt another plan"})
    lead(f"{place}/recusals", {"motion_id": second["id"], "reason": REMARK})
    lead(f"{place}/members/{taken['id']}/remove", {"note": REMARK})

    school, person = new_school(), new_beneficiary(new_school())
    visit = lead(
        f"coordination/schools/{school.pk}/windows",
        {"workspace_id": made["id"], "title": "Visit", "starts_at": _at(3), "ends_at": _at(3, 2)},
    )
    lead(f"coordination/windows/{visit['id']}", {"note": REMARK}, version=1, method="patch")
    contact = {"workspace_id": made["id"], "beneficiary_ids": [str(person.pk)], "channel": "visit"}
    lead("coordination/contacts", {**contact, "contact_on": timezone.localdate().isoformat()})
    office(f"{place}/archive", {"reason": "Merged into another"}, version=1)
    return [office, lead]


def _sharing() -> list[Twice]:
    ours, theirs = Team(), Team()
    proposer, chair, accepter = (Twice(signed_in(one)) for one in (ours.member, ours.chair, theirs.chair))
    link = proposer(
        "collaboration-links",
        {
            "source_committee_id": str(ours.place.pk),
            "target_code": theirs.place.code,
            "link_type": "resource",
            "resource_type": "committee_motion",
            "resource_id": str(motion(ours.member, ours.place).pk),
            "purpose": REMARK,
            "days": 30,
        },
    )
    one = f"collaboration-links/{link['id']}"
    chair(f"{one}/approve-source", {}, version=1)
    accepter(f"{one}/accept-target", {}, version=2)
    accepter(f"{one}/revoke", {"reason": REMARK}, version=3)
    return [proposer, chair, accepter]


def _coming_of_age() -> list[Twice]:
    school, (user, linked) = new_school(), new_graduate(new_school())
    person = new_beneficiary(school)
    queue_majority_transitions(now=timezone.now())
    steward, admin = (Twice(signed_in(staff(role))) for role in (Role.RECORDS_STEWARD, Role.SYSTEM_ADMIN))
    evidence = {"evidence_document_ref": "ID file 12", "date_of_birth": "2001-05-04", "note": REMARK}
    for row in (person, linked):
        case = _case_id(steward.client, row.kh_code)
        steward(f"majority-transitions/{case}/verify", evidence, version=1)
    case = _case_id(steward.client, person.kh_code)
    admin(f"majority-transitions/{case}/invite", {"email": "adult@example.invalid", "reason": REMARK}, version=2)
    admin(f"majority-transitions/{_case_id(steward.client, linked.kh_code)}/invite", {"reason": REMARK}, version=2)
    portal = Twice(signed_in(user))
    answers = [{"purpose": purpose, "action": "granted"} for purpose in ConsentPurpose]
    portal("portal/adult-consent", {"policy_version": CONSENT_POLICY_VERSION, "answers": answers, "note": REMARK})
    return [steward, admin, portal]


def _appointments() -> list[Twice]:
    first, second = (Twice(signed_in(person)) for person in custodians())
    for decision in ("approve", "reject"):
        asked = first(
            "safeguarding-appointments",
            {
                "target_user_id": str(new_account().pk),
                "scope_type": "ORGANIZATION",
                "clearance": "focal_point",
                "vetting_reference": "VET-7",
                "reason": REMARK,
            },
        )
        second(f"safeguarding-appointments/{asked['id']}/{decision}", {"note": REMARK})
    return [first, second]


def test_opening_shared_records_one_by_one_stops_at_the_reading_limit(settings: Any) -> None:
    ours, theirs = Team(), Team()
    links = [share(ours, theirs, motion(ours.member, ours.place)).link for _ in range(3)]
    client = signed_in(theirs.member)
    settings.SENSITIVE_READ_LIMITS = {"default": {"hour": 2, "day": 9}}
    paths = [f"{API}/collaboration-links/{link.pk}" for link in links]
    assert [client.get(path).status_code for path in (*paths[:2], paths[0])] == [200, 200, 200]
    refused = client.get(paths[2])
    assert (refused.status_code, refused.json()["error"]["code"]) == (428, "access_budget_exceeded")


def test_someone_lists_their_committees_first_and_then_works_in_one_at_a_time() -> None:
    ours, theirs = Team(), Team()
    seat(ours.member, theirs.place, Office.SECRETARY)
    items = {team: motion(team.chair, team.place) for team in (ours, theirs)}
    client = signed_in(current(ours.member))
    own = {row["workspace_id"]: row for row in client.get(f"{API}/workspaces/mine").json()["items"]}
    assert {(row["slug"], row["office"]) for row in own.values()} == {
        (ours.place.slug, "member"),
        (theirs.place.slug, "secretary"),
    }
    grants = {str(row.scope_id): row for row in _grants(ours.member)}
    for team, other in ((ours, theirs), (theirs, ours)):
        chosen = grants[str(team.place.pk)]
        assert own[str(team.place.pk)]["grant_id"] == str(chosen.pk)
        choose(client, chosen)
        listed = client.get(f"{API}/workspaces/{team.place.pk}/motions").json()["items"]
        assert [row["id"] for row in listed] == [str(items[team].pk)]
        for path in ("", "/motions", "/members", f"/motions/{items[other].pk}"):
            assert client.get(f"{API}/workspaces/{other.place.pk}{path}").status_code == 404, path


def _grants(person: AppUser) -> list[RoleGrant]:
    with rls_transaction(SYSTEM_CONTEXT):
        return list(RoleGrant.objects.filter(user=person, revoked_at__isnull=True))


def test_someone_elses_committee_and_one_that_does_not_exist_read_the_same() -> None:
    client, other = signed_in(Team().chair), committee()
    missing = "00000000-0000-4000-8000-000000000001"
    for path in ("", "/motions", "/members", "/guests"):
        answers = [client.get(f"{API}/workspaces/{key}{path}") for key in (other.pk, missing)]
        assert [answer.status_code for answer in answers] == [404, 404]
        assert _plain(answers[0].json()) == _plain(answers[1].json())


def _plain(body: dict[str, Any]) -> dict[str, Any]:
    return {name: value for name, value in body.items() if name != "request_id"}


def test_an_administrator_cannot_tell_whether_a_safeguarding_committee_is_at_work() -> None:
    """The same questions, asked before one exists and while it is busy, get the same answers to the byte."""
    known, school = Team(), new_school()
    group = [str(new_beneficiary(school).pk) for _ in range(5)]
    item = motion(known.chair, known.place)
    admin = signed_in(staff(Role.SYSTEM_ADMIN))
    chair = signed_in(known.chair)
    period = {"starts_at": "2026-01-01T00:00:00Z", "ends_at": "2026-12-31T00:00:00Z"}
    check = {"beneficiary_ids": group, "proposed_date": timezone.localdate().isoformat()}
    calendar, load = f"{API}/coordination/schools/{school.pk}/windows", f"{API}/coordination/beneficiaries/check-load"

    def answers() -> list[tuple[int, bytes]]:
        asked: list[Callable[[], Any]] = [
            lambda: admin.get(f"{API}/workspaces"),
            lambda: admin.get(f"{API}/scopes", {"kind": "COMMITTEE"}),
            lambda: admin.get(f"{API}/workspaces/{known.place.pk}/members"),
            lambda: admin.get(calendar, period),
            lambda: chair.get(calendar, period),
            lambda: chair.get(f"{API}/workspaces/{known.place.pk}/motions/{item.pk}"),
            lambda: chair.get(f"{API}/collaboration-links"),
            lambda: chair.post(load, check, content_type="application/json"),
        ]
        found = [ask() for ask in asked]
        return [(answer.status_code, answer.content) for answer in found]

    before = answers()
    assert {status for status, _ in before} == {200}
    pair = custodians()
    hidden = committee(is_safeguarding_compartment=True)
    lead = compartment_member(hidden, pair, Office.CHAIR)
    vote(lead, motion(lead, hidden))
    assert answers() == before
    for path in ("", "/members", "/motions"):
        assert admin.get(f"{API}/workspaces/{hidden.pk}{path}").status_code == 404
    assert signed_in(lead).get(f"{API}/workspaces/{hidden.pk}/motions").json()["items"]


def test_an_administrator_never_opens_a_motion() -> None:
    team = Team()
    item = motion(team.chair, team.place)
    admin = signed_in(staff(Role.SYSTEM_ADMIN))
    for path in ("motions", f"motions/{item.pk}"):
        refused = admin.get(f"{API}/workspaces/{team.place.pk}/{path}")
        assert refused.status_code in (403, 404)
        assert "Adopt the plan" not in refused.content.decode()


def test_changes_that_matter_need_a_fresh_check_and_the_latest_version() -> None:
    team = Team()
    item = motion(team.secretary, team.place)
    path = f"{API}/workspaces/{team.place.pk}/motions/{item.pk}/finalize"
    body = {"outcome": "withdraw"}
    stale = send(signed_in(team.chair, step_up=False), path, body, version=1)
    assert (stale.status_code, stale.json()["error"]["code"]) == (403, "step_up_required")
    client = signed_in(team.chair)
    assert send(client, path, body).status_code == 428
    assert send(client, path, body, version=9).status_code == 412
    assert send(client, path, body, version=1, key=None).status_code == 400
    assert send(client, path, body, version=1).json()["status"] == "withdrawn"


def test_a_guest_reaches_only_what_was_pinned() -> None:
    team, guest = Team(), new_account("Guest")
    shown, kept = motion(team.chair, team.place), motion(team.chair, team.place)
    pin = {"user_id": str(guest.pk), "resource_type": "committee_motion", "resource_id": str(shown.pk)}
    assert send(signed_in(team.chair), f"{API}/workspaces/{team.place.pk}/guests", pin).status_code == 201
    client = signed_in(guest)
    [record] = client.get(f"{API}/pinned-records").json()["items"]
    assert record["motion"]["id"] == str(shown.pk)
    for path in ("workspaces", f"workspaces/{team.place.pk}/motions/{kept.pk}", "beneficiaries", "schools"):
        assert client.get(f"{API}/{path}").status_code in (403, 404), path


def test_only_people_on_a_committee_find_a_school_for_a_visit() -> None:
    school = new_school("Lakeside School")
    client = signed_in(Team().member)
    found = client.get(f"{API}/coordination/schools", {"search": "lakes"}).json()
    assert found == {"items": [{"id": str(school.pk), "name": "Lakeside School"}], "has_more": False}
    outsider = new_account("Editor")
    grant(outsider, Role.CONTENT_EDITOR)
    assert signed_in(outsider).get(f"{API}/coordination/schools").status_code == 403

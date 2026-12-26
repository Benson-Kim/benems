"""Approving a plan, and recording who came without costing an approval."""

from __future__ import annotations

from typing import Any

import pytest

from apps.beneficiaries.domain.values import BeneficiaryStage
from apps.identity.domain.roles import Role, ScopeType, SensitivityTier
from apps.missions import models as m
from apps.missions.domain.enums import ApprovalCategory, PhaseCommand, PrimaryGroup
from apps.missions.services.plan import compute_programme_digest
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.missions.support import Programme, api, error_of, fresh, holding, person, proved, send
from tests.people import new_beneficiary, new_school, signed_in

pytestmark = pytest.mark.django_db
SAFE = {"category": "SAFEGUARDING", "outcome": "APPROVED"}
PLAN = {"category": "OPERATIONS", "outcome": "APPROVED"}


def _decide(client: Any, programme: Programme, body: dict[str, str]) -> Any:
    return send(
        client,
        "post",
        f"mission-trips/{programme.trip.pk}/approvals",
        body,
        version=fresh(programme.trip).version,
    )


def test_safeguarding_is_decided_only_by_someone_cleared_for_it(programme: Programme) -> None:
    for user in (person(Role.SYSTEM_ADMIN), programme.coordinator, person(Role.MISSION_TEAM_MEMBER)):
        assert _decide(signed_in(user), programme, SAFE).status_code == 403
    lifted = holding(
        Role.MISSION_COORDINATOR,
        ScopeType.EVENT,
        programme.trip.pk,
        include_descendants=True,
        sensitivity_tier=SensitivityTier.SAFEGUARDING.value,
        has_safeguarding_grant=True,
    )
    for user in (programme.focal_point, lifted):
        decided = _decide(signed_in(user), programme, SAFE)
        assert decided.status_code == 201, decided.json()
        assert decided.json()["decided_by_id"] == str(user.pk)
    # Clearance for safeguarding is no authority over the rest of the plan.
    assert _decide(signed_in(programme.focal_point), programme, PLAN).status_code == 403


def test_a_decision_needs_a_fresh_proof_of_who_decides(programme: Programme) -> None:
    client = signed_in(programme.coordinator, step_up=False)
    assert error_of(_decide(client, programme, PLAN))["code"] == "step_up_required"
    proved(programme.coordinator, seconds_ago=301)
    assert error_of(_decide(client, programme, PLAN))["code"] == "step_up_required"
    proved(programme.coordinator, seconds_ago=280)
    assert _decide(client, programme, PLAN).status_code == 201


def test_someone_who_sees_the_trip_alone_does_not_decide_on_it(programme: Programme) -> None:
    narrow = holding(Role.MISSION_COORDINATOR, ScopeType.EVENT, programme.trip.pk, include_descendants=False)
    assert _decide(signed_in(narrow), programme, PLAN).status_code == 403


def test_only_a_current_approval_is_withdrawn(programme: Programme) -> None:
    client = signed_in(programme.coordinator)
    withdraw = {**PLAN, "outcome": "WITHDRAWN"}
    assert error_of(_decide(client, programme, withdraw))["code"] == "approval_missing"
    assert _decide(client, programme, PLAN).status_code == 201
    assert _decide(client, programme, withdraw).status_code == 201
    assert _decide(client, programme, withdraw).status_code == 409
    listed = client.get(api(f"mission-trips/{programme.trip.pk}/approvals")).json()["items"]
    assert [one["outcome"] for one in listed] == ["WITHDRAWN", "APPROVED"]


def test_what_happens_on_the_day_leaves_the_approved_plan_alone(programme: Programme) -> None:
    count = programme.count()
    guest, attendee = programme.participant(), programme.participant(programme.visit)
    item = programme.item()
    client = signed_in(programme.coordinator)
    programme.confirm_trip()
    revision, digest = programme.revision, compute_programme_digest(programme.trip.pk)
    day = f"retreat-days/{programme.days[0].pk}"
    visit = f"school-visits/{programme.visit.pk}"
    written = [
        send(client, "patch", visit, {"actual_count": 58}, version=fresh(programme.visit).version),
        send(client, "patch", f"{day}/school-counts/{count.pk}", {"actual_count": 39}, version=1),
        send(
            client,
            "post",
            f"{day}/attendance",
            {"entries": [{"participation_id": str(guest.pk), "attendance": "ATTENDED"}]},
        ),
        send(
            client,
            "patch",
            f"events/{programme.visit.pk}/participants/{attendee.pk}",
            {"attendance": "ATTENDED"},
            version=1,
        ),
        send(client, "patch", f"events/{programme.trip.pk}/logistics/{item.pk}", {"state": "REQUESTED"}, version=1),
        send(
            client,
            "patch",
            f"events/{programme.trip.pk}/logistics/{item.pk}",
            {"state": "CONFIRMED", "confirmed_quantity": 2},
            version=2,
        ),
    ]
    assert [one.status_code for one in written] == [200] * 6, [one.json() for one in written]
    assert written[0].json()["planned_count"] == 60
    assert written[1].json()["planned_count"] == 40
    assert programme.revision == revision
    assert compute_programme_digest(programme.trip.pk) == digest
    assert client.get(api(f"mission-trips/{programme.trip.pk}")).json()["plan"]["readiness"] == "READY"
    programme.move(PhaseCommand.START)


def test_a_changed_plan_costs_its_approvals(programme: Programme) -> None:
    count, item = programme.count(), programme.item()
    client = signed_in(programme.coordinator)
    trip = f"mission-trips/{programme.trip.pk}"
    changes = [
        (f"retreat-days/{programme.days[0].pk}/school-counts/{count.pk}", {"planned_count": 41}, 1),
        (f"events/{programme.trip.pk}/logistics/{item.pk}", {"required_quantity": 3}, 1),
        (f"retreat-days/{programme.days[0].pk}", {"venue": "Field"}, 1),
        (f"retreat-sessions/{programme.sessions[0].pk}", {"title": "Welcome"}, 1),
    ]
    for path, body, version in changes:
        programme.approve_all()
        assert client.get(api(trip)).json()["plan"]["readiness"] == "READY", path
        before = programme.revision
        changed = send(client, "patch", path, body, version=version)
        assert changed.status_code == 200, changed.json()
        plan = client.get(api(trip)).json()["plan"]
        assert programme.revision == before + 1, path
        assert plan["readiness"] == "REVIEW_REQUIRED", path
        assert [one["current"] for one in plan["approvals"]] == [None, None, None]
        assert {one["previous"]["outcome"] for one in plan["approvals"]} == {"APPROVED"}


def test_counting_pupils_and_planning_them_are_two_authorities(programme: Programme) -> None:
    count, day = programme.count(), programme.days[0]
    facilitator = signed_in(holding(Role.GRADUATE_FACILITATOR, ScopeType.RETREAT_DAY, day.pk))
    path = f"retreat-days/{day.pk}/school-counts/{count.pk}"
    assert send(facilitator, "patch", path, {"planned_count": 1}, version=1).status_code == 403
    assert send(facilitator, "patch", path, {"planned_count": 1, "actual_count": 1}, version=1).status_code == 403
    counted = send(facilitator, "patch", path, {"actual_count": 38}, version=1)
    assert counted.status_code == 200, counted.json()
    assert (counted.json()["planned_count"], counted.json()["actual_count"]) == (40, 38)
    shown = facilitator.get(api(f"retreat-days/{day.pk}")).json()
    assert (shown["can_edit"], shown["can_record"], shown["can_plan_counts"]) == (False, True, False)


@pytest.mark.parametrize("role", [Role.EVENT_COORDINATOR, Role.LEADERSHIP_COORDINATOR])
def test_a_new_visit_plans_pupils_only_with_that_authority(programme: Programme, role: Role) -> None:
    client = signed_in(holding(role, ScopeType.EVENT, programme.trip.pk, include_descendants=True))
    path = f"mission-trips/{programme.trip.pk}"

    def add(**fields: Any) -> Any:
        body = {"school_id": str(new_school().pk), **fields}
        return send(client, "post", f"{path}/school-visits", body, version=fresh(programme.trip).version)

    assert add(planned_count=30).status_code == 403
    added = add()
    assert added.status_code == 201, added.json()
    assert added.json()["planned_count"] is None
    assert client.get(api(path)).json()["can_plan_counts"] is False


@pytest.mark.parametrize(
    "extra",
    [
        {"student_name": "Asha Example"},
        {"students": [{"name": "Asha"}]},
        {"guardian_phone": "+254700000000"},
        {"medical_notes": "None"},
        {"roster_reference": "Asha Example"},
    ],
)
def test_a_school_count_takes_nothing_about_a_pupil(programme: Programme, extra: dict[str, Any]) -> None:
    client = signed_in(programme.coordinator)
    path = f"retreat-days/{programme.days[0].pk}/school-counts"
    body = {"school_id": str(programme.school.pk), "planned_count": 10, **extra}
    refused = send(client, "post", path, body)
    assert refused.status_code in {400, 422}
    assert "Asha" not in refused.content.decode()


def test_attendance_at_a_retreat_comes_from_its_days(programme: Programme) -> None:
    client = signed_in(programme.coordinator)
    guest = programme.participant()
    direct = send(
        client,
        "patch",
        f"events/{programme.retreat.pk}/participants/{guest.pk}",
        {"attendance": "ATTENDED"},
        version=1,
    )
    assert error_of(direct)["code"] == "attendance_rolled_up"

    def record(day: m.RetreatDay, value: str, version: int | None = None) -> Any:
        entry = {"participation_id": str(guest.pk), "attendance": value, "version": version}
        return send(client, "post", f"retreat-days/{day.pk}/attendance", {"entries": [entry]})

    assert record(programme.days[0], "ABSENT").status_code == 200
    assert fresh(guest).attendance == "ABSENT"
    second = record(programme.days[1], "ATTENDED")
    assert second.json()["items"][0]["version"] == 1
    assert fresh(guest).attendance == "ATTENDED"
    assert record(programme.days[1], "ABSENT").status_code == 412
    assert record(programme.days[1], "EXCUSED", version=1).status_code == 200
    assert fresh(guest).attendance == "ABSENT"
    stranger = programme.participant(programme.visit)
    body = {"entries": [{"participation_id": str(stranger.pk), "attendance": "ATTENDED"}]}
    assert send(client, "post", f"retreat-days/{programme.days[0].pk}/attendance", body).status_code == 404


def test_a_graduate_leader_is_a_graduate_and_a_visitor_need_not_be(programme: Programme) -> None:
    client = signed_in(programme.coordinator)
    path = f"events/{programme.retreat.pk}/participants"
    school = new_school()
    student = new_beneficiary(school, "Student Example", stage=BeneficiaryStage.SECONDARY.value)
    graduate = new_beneficiary(school, "Graduate Example")
    visitor = programme.member()
    assert send(client, "post", path, {"member_id": str(visitor.pk), "group": "US_BOARD"}).status_code == 201
    body = {"group": PrimaryGroup.GRAD_LEADER.value}
    unlinked = programme.member()
    refused = send(client, "post", path, {**body, "member_id": str(unlinked.pk)})
    assert error_of(refused)["code"] == "graduate_link_missing"
    leader = programme.member()
    with rls_transaction(SYSTEM_CONTEXT):
        type(leader).objects.filter(pk=unlinked.pk).update(graduate_id=student.pk)
        type(leader).objects.filter(pk=leader.pk).update(graduate_id=graduate.pk)
    assert send(client, "post", path, {**body, "member_id": str(unlinked.pk)}).status_code == 409
    added = send(client, "post", path, {**body, "member_id": str(leader.pk)})
    assert added.status_code == 201, added.json()
    assert send(client, "post", path, {**body, "member_id": str(leader.pk)}).status_code == 409


def test_every_category_is_decided_for_itself(programme: Programme) -> None:
    programme.move(PhaseCommand.PLAN)
    programme.decide(ApprovalCategory.OPERATIONS)
    client = signed_in(programme.coordinator)
    assert _decide(client, programme, {"category": "SCHOOL_PERMISSION", "outcome": "REJECTED"}).status_code == 201
    plan = client.get(api(f"mission-trips/{programme.trip.pk}")).json()["plan"]
    assert plan["readiness"] == "BLOCKED"
    assert plan["unmet"] == ["SCHOOL_PERMISSION_APPROVAL", "SAFEGUARDING_APPROVAL"]

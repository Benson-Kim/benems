"""A case from application to award over the API, and what each step refuses."""

from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import timedelta
from typing import Any

import pytest
from django.utils import timezone
from pytest_django import Settings

from apps.identity.domain.roles import Role
from apps.identity.models import AppUser, RoleGrant
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.scholarships.domain.enums import ScoreVisibility
from apps.scholarships.models import ScholarshipCycle
from tests.conftest import choose, sign_in
from tests.scholarships.support import (
    REASON,
    Office,
    assignment_of,
    award_of,
    draft_rules,
    fresh,
    latest_review,
    link_graduate,
    new_graduate,
    new_office,
    open_cycle,
    own_record,
    person,
    scores_shown,
    send,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("production_database")]


def _code(response: Any) -> tuple[int, str]:
    return response.status_code, response.json()["error"]["code"]


def _start(office: Office, client: Any, **extra: Any) -> Any:
    body = {"cycle_id": office.cycle.pk, "graduate_id": office.graduate.id, "course_label": "BSc Nursing", **extra}
    return send(client, "POST", "me/scholarship-applications", body)


@pytest.mark.usefixtures("decisions_open")
def test_a_case_goes_from_application_to_a_completed_award(office: Office) -> None:
    graduate, coordinator = sign_in(office.graduate.user), sign_in(office.coordinator)
    reviewer, approver = sign_in(office.reviewer), sign_in(office.approver)

    created = _start(office, graduate)
    assert created.status_code == 201, created.content
    app_id = created.json()["id"]
    assert created["ETag"] == '"1"'
    mine = f"me/scholarship-applications/{app_id}"
    case = f"scholarship-applications/{app_id}"
    submitted = send(graduate, "POST", f"{mine}/transition", {"action": "SUBMIT"}, version=1)
    assert submitted.json()["state"] == "SUBMITTED", submitted.content

    assigned = send(
        coordinator,
        "POST",
        f"{case}/review-assignments",
        {"action": "ASSIGN", "reviewer_id": office.reviewer.pk},
        version=2,
    )
    assert assigned.status_code == 200, assigned.content
    assert assigned.json()["application_state"] == "UNDER_REVIEW"
    assignment_id = assigned.json()["assignment_id"]

    detail = reviewer.get(f"/api/v1/{case}").json()
    assert detail["viewer"]["can_recommend"] is True
    assert detail["viewer"]["can_manage"] is False
    reviewed = send(
        reviewer,
        "POST",
        f"review-assignments/{assignment_id}/reviews",
        {
            "recommendation": "AWARD",
            "rationale": REASON,
            "case_revision": detail["current_revision"],
            "expected_application_version": detail["version"],
        },
        version=detail["viewer"]["assignment_version"],
    )
    assert reviewed.status_code == 201, reviewed.content
    assert reviewed.json()["application_state"] == "DECISION_READY"
    assert graduate.get(f"/api/v1/{mine}").json()["state"] == "UNDER_REVIEW"

    decided = send(
        approver,
        "POST",
        f"{case}/decisions",
        {
            "outcome": "APPROVED",
            "reason": REASON,
            "case_revision": 1,
            "supporting_review_id": reviewed.json()["id"],
        },
        version=reviewed.json()["application_version"],
    )
    assert decided.status_code == 201, decided.content
    assert approver.get(f"/api/v1/{case}/decisions").json()["items"][0]["outcome"] == "APPROVED"

    award = send(
        coordinator,
        "POST",
        "scholarship-awards",
        {
            "application_id": app_id,
            "starts_on": "2026-01-01",
            "ends_on": "2099-12-31",
            "amount_minor": 1_000_000,
            "currency": "KES",
            "conditions": "Stay enrolled.",
            "reason": REASON,
        },
        version=decided.json()["version"],
    )
    assert award.status_code == 201, award.content
    path = f"scholarship-awards/{award.json()['id']}"
    version = award.json()["version"]
    for action, state in [
        ("ACTIVATE", "ACTIVE"),
        ("HOLD", "ON_HOLD"),
        ("RESUME", "ACTIVE"),
        ("COMPLETE", "COMPLETED"),
    ]:
        moved = send(coordinator, "POST", f"{path}/transition", {"action": action, "reason": REASON}, version=version)
        assert moved.status_code == 200, moved.content
        assert moved.json()["state"] == state
        version = moved.json()["version"]
    assert [step["action"] for step in coordinator.get(f"/api/v1/{path}").json()["history"]] == [
        "COMPLETE",
        "RESUME",
        "HOLD",
        "ACTIVATE",
        "CREATE",
    ]
    history = graduate.get(f"/api/v1/{mine}/award-history").json()["items"]
    assert [step["state"] for step in history] == [
        "PENDING_ACTIVATION",
        "ACTIVE",
        "ON_HOLD",
        "ACTIVE",
        "COMPLETED",
    ]
    assert all(set(step) == {"sequence", "action", "state", "at"} for step in history)


def test_decisions_stay_closed_until_the_policy_is_ratified(office: Office) -> None:
    app = office.ready()
    approver = sign_in(office.approver)
    assert approver.get("/api/v1/scholarship-summary").json()["decisions_enabled"] is False
    body = {
        "outcome": "APPROVED",
        "reason": REASON,
        "case_revision": 1,
        "supporting_review_id": latest_review(app).pk,
    }
    refused = send(approver, "POST", f"scholarship-applications/{app.pk}/decisions", body, version=app.version)
    assert _code(refused) == (409, "policy_ratification_required")
    assert fresh(app).state == "DECISION_READY"


@pytest.mark.usefixtures("decisions_open")
def test_whoever_reviewed_cannot_decide_even_after_being_removed(office: Office) -> None:
    office = scores_shown(office)
    app = office.under_review()
    office.assign(app, office.approver)
    office.review(app, office.approver)
    office.review(app)
    coordinator, approver = sign_in(office.coordinator), sign_in(office.approver)
    removed = send(
        coordinator,
        "POST",
        f"scholarship-applications/{app.pk}/review-assignments",
        {"action": "REMOVE", "reviewer_id": office.approver.pk, "reason": REASON},
        version=fresh(app).version,
    )
    assert removed.status_code == 200, removed.content
    current = fresh(app)
    assert current.state == "DECISION_READY"
    body = {
        "outcome": "APPROVED",
        "reason": REASON,
        "case_revision": current.current_revision,
        "supporting_review_id": latest_review(app).pk,
    }
    refused = send(approver, "POST", f"scholarship-applications/{app.pk}/decisions", body, version=current.version)
    assert _code(refused) == (403, "permission_denied")
    assert fresh(app).state == "DECISION_READY"


def test_a_material_change_makes_recommendations_out_of_date(office: Office) -> None:
    app = office.ready()
    coordinator = sign_in(office.coordinator)
    path = f"scholarship-applications/{app.pk}"
    changed = send(
        coordinator,
        "PATCH",
        path,
        {"course_label": "BSc Midwifery", "summary": REASON, "is_material": False},
        version=app.version,
    )
    assert changed.json()["state"] == "UNDER_REVIEW", changed.content
    assert changed.json()["current_material_revision"] == changed.json()["current_revision"] == 2
    assert coordinator.get(f"/api/v1/{path}").json()["reviews"][0]["is_current"] is False


@pytest.mark.parametrize("nothing", ["left out", "the same course", "the same item"])
@pytest.mark.parametrize("declared", [True, False])
def test_staff_cannot_make_recommendations_out_of_date_without_a_change(
    db: None, settings: Settings, nothing: str, declared: bool
) -> None:
    settings.SCHOLARSHIP_DECISIONS_ENABLED = True
    office = new_office(checklist=["fees"])
    shown = ScoreVisibility.VISIBLE_TO_ASSIGNED_REVIEWERS
    office = replace(office, cycle=open_cycle(office.coordinator, checklist=["fees"], visibility=shown))
    admin = person(Role.SYSTEM_ADMIN)
    app = office.submitted()
    office.assign(app, admin)
    client = sign_in(admin)
    path = f"scholarship-applications/{app.pk}"
    settled = {"checklist": [{"item_key": "fees", "status": "VERIFIED", "evidence_ref": "File 12"}], "summary": REASON}
    assert send(client, "PATCH", path, settled, version=fresh(app).version).status_code == 200
    review = office.review(app, admin)
    before = fresh(app)
    assert before.state == "DECISION_READY"
    same: dict[str, dict[str, Any]] = {
        "left out": {},
        "the same course": {"course_label": "BSc Nursing"},
        "the same item": {"checklist": settled["checklist"]},
    }
    body = {"summary": REASON, "is_material": declared} | same[nothing]
    assert _code(send(client, "PATCH", path, body, version=before.version)) == (400, "validation_failed")
    after = fresh(app)
    assert (after.version, after.current_revision, after.current_material_revision) == (
        before.version,
        before.current_revision,
        before.current_material_revision,
    )
    decision = {
        "outcome": "APPROVED",
        "reason": REASON,
        "case_revision": after.current_revision,
        "supporting_review_id": review.pk,
    }
    refused = send(client, "POST", f"{path}/decisions", decision, version=after.version)
    assert _code(refused) == (403, "permission_denied")


@pytest.mark.parametrize(("sent", "state"), [({}, "UNDER_REVIEW"), ({"is_material": False}, "DECISION_READY")])
def test_recorded_information_is_reviewed_again_unless_declared_small(
    office: Office, sent: dict[str, bool], state: str
) -> None:
    app = office.ready()
    client, path = sign_in(office.coordinator), f"scholarship-applications/{app.pk}/transition"
    asked = send(client, "POST", path, {"action": "REQUEST_INFORMATION", "reason": REASON}, version=app.version)
    body = {"action": "RECORD_INFORMATION", "reason": REASON} | sent
    recorded = send(client, "POST", path, body, version=asked.json()["version"])
    assert recorded.json()["state"] == state, recorded.content
    assert recorded.json()["current_material_revision"] == (1 if sent else recorded.json()["current_revision"])


def test_information_is_asked_for_and_answered(office: Office) -> None:
    app = office.submitted()
    coordinator, graduate = sign_in(office.coordinator), sign_in(office.graduate.user)
    asked = send(
        coordinator,
        "POST",
        f"scholarship-applications/{app.pk}/transition",
        {"action": "REQUEST_INFORMATION", "reason": "Send your fee statement."},
        version=app.version,
    )
    assert asked.json()["state"] == "NEEDS_INFORMATION", asked.content
    mine = f"me/scholarship-applications/{app.pk}"
    shown = graduate.get(f"/api/v1/{mine}").json()
    assert shown["information_request"] == "Send your fee statement."
    answered = send(graduate, "PATCH", mine, {"course_label": "BSc Law", "summary": REASON}, version=shown["version"])
    assert answered.status_code == 200, answered.content
    back = send(graduate, "POST", f"{mine}/transition", {"action": "SUBMIT"}, version=answered.json()["version"])
    assert back.json()["state"] == "SUBMITTED"
    assert graduate.get(f"/api/v1/{mine}").json()["information_request"] == ""


@pytest.mark.usefixtures("decisions_open")
def test_reconsidering_holds_the_award_and_approving_again_releases_it(office: Office) -> None:
    app = office.approved()
    office.award(app)
    app = fresh(app)
    approver = sign_in(office.approver)
    reopened = send(
        approver,
        "POST",
        f"scholarship-applications/{app.pk}/reconsider",
        {"reason": REASON, "award_action": "HOLD"},
        version=app.version,
    )
    assert reopened.status_code == 200, reopened.content
    assert reopened.json()["state"] == "UNDER_REVIEW"
    held = award_of(app)
    assert (held.state, held.hold_kind, held.pre_hold_state) == ("ON_HOLD", "RECONSIDERATION", "PENDING_ACTIVATION")
    office.review(app)
    office.decide(app)
    released = award_of(app)
    assert (released.state, released.hold_kind) == ("PENDING_ACTIVATION", "")
    assert released.effective_decision_id == fresh(app).effective_decision_id


@pytest.mark.usefixtures("decisions_open")
def test_withdrawing_a_reopened_application_ends_its_award(office: Office) -> None:
    app = office.approved()
    office.award(app)
    approver, graduate = sign_in(office.approver), sign_in(office.graduate.user)
    path = f"scholarship-applications/{app.pk}/reconsider"
    send(approver, "POST", path, {"reason": REASON, "award_action": "HOLD"}, version=fresh(app).version)
    withdrawn = send(
        graduate,
        "POST",
        f"me/scholarship-applications/{app.pk}/transition",
        {"action": "WITHDRAW", "reason": REASON},
        version=fresh(app).portal_version,
    )
    assert withdrawn.json()["state"] == "WITHDRAWN", withdrawn.content
    assert award_of(app).state == "CANCELLED"


def test_a_checklist_item_keeps_a_case_from_being_ready(db: None) -> None:
    office = new_office(checklist=["fee_statement"])
    app = office.ready()
    assert app.state == "UNDER_REVIEW"
    coordinator = sign_in(office.coordinator)
    path = f"scholarship-applications/{app.pk}"
    checked = send(
        coordinator,
        "PATCH",
        path,
        {"checklist": [{"item_key": "fee_statement", "status": "VERIFIED"}], "summary": REASON},
        version=app.version,
    )
    assert checked.status_code == 200, checked.content
    office.review(app)
    assert fresh(app).state == "DECISION_READY"
    item = coordinator.get(f"/api/v1/{path}").json()["checklist"][0]
    assert item["verified_by_name"] == office.coordinator.email


@pytest.mark.parametrize(
    ("extra", "status"),
    [({"state": "APPROVED"}, 400), ({"source": "HISTORICAL_IMPORT"}, 400), ({"version": 9}, 400)],
)
def test_a_client_cannot_set_what_the_server_decides(office: Office, extra: dict[str, Any], status: int) -> None:
    assert _start(office, sign_in(office.graduate.user), **extra).status_code == status


def test_one_application_per_graduate_and_cycle(office: Office) -> None:
    office.apply()
    assert _code(_start(office, sign_in(office.graduate.user))) == (409, "duplicate_application")


def test_versions_are_needed_and_checked(office: Office) -> None:
    app = office.submitted()
    client = sign_in(office.coordinator)
    path, body = f"scholarship-applications/{app.pk}", {"course_label": "BSc Law", "summary": REASON}
    assert _code(send(client, "PATCH", path, body)) == (428, "precondition_required")
    assert _code(send(client, "PATCH", path, body, version=1)) == (412, "precondition_failed")


def test_step_up_is_needed_for_what_cannot_easily_be_undone(office: Office) -> None:
    app = office.ready()
    approver, coordinator = sign_in(office.approver, step_up=False), sign_in(office.coordinator, step_up=False)
    body = {"outcome": "APPROVED", "reason": REASON, "case_revision": 1, "supporting_review_id": uuid.uuid4()}
    case = f"scholarship-applications/{app.pk}"
    attempts = [
        send(approver, "POST", f"{case}/decisions", body, version=1),
        send(approver, "POST", f"{case}/reconsider", {"reason": REASON, "award_action": "HOLD"}, version=1),
        send(coordinator, "POST", f"scholarship-cycles/{office.cycle.pk}/state", {"action": "CLOSE"}, version=2),
        send(coordinator, "POST", "scholarship-awards", {"application_id": app.pk, "reason": REASON}, version=1),
        send(
            coordinator,
            "POST",
            f"scholarship-awards/{uuid.uuid4()}/transition",
            {"action": "HOLD", "reason": REASON},
            version=1,
        ),
    ]
    assert {_code(attempt) for attempt in attempts} == {(403, "step_up_required")}


def test_a_closed_cycle_takes_no_new_applications(office: Office) -> None:
    coordinator = sign_in(office.coordinator)
    closed = send(
        coordinator,
        "POST",
        f"scholarship-cycles/{office.cycle.pk}/state",
        {"action": "CLOSE"},
        version=office.cycle.version,
    )
    assert closed.json()["state"] == "CLOSED", closed.content
    assert _code(_start(office, sign_in(office.graduate.user))) == (409, "cycle_closed")


def test_a_conflict_is_permanent_and_closes_the_case_to_the_reviewer(office: Office) -> None:
    app = office.ready()
    reviewer, coordinator = sign_in(office.reviewer), sign_in(office.coordinator)
    assignment = assignment_of(app, office.reviewer)
    path = f"scholarship-applications/{app.pk}"
    body = {"reason": "We are related.", "expected_application_version": app.version}
    declared = send(
        reviewer,
        "POST",
        f"{path}/review-assignments/{assignment.pk}/conflict",
        body,
        version=assignment.version,
        key="declare-once",
    )
    assert declared.status_code == 201, declared.content
    assert reviewer.get(f"/api/v1/{path}").status_code == 404
    assert fresh(app).state == "SUBMITTED"
    again = send(
        reviewer,
        "POST",
        f"{path}/review-assignments/{assignment.pk}/conflict",
        body,
        version=assignment.version,
        key="declare-once",
    )
    assert again["Idempotent-Replayed"] == "true"
    assert again["ETag"] == declared["ETag"]
    back = send(
        coordinator,
        "POST",
        f"{path}/review-assignments",
        {"action": "ASSIGN", "reviewer_id": office.reviewer.pk},
        version=fresh(app).version,
    )
    assert _code(back) == (409, "invalid_state_transition")


def test_the_reviewer_choices_leave_out_people_who_cannot_review(office: Office) -> None:
    app = office.under_review()
    spare = person(Role.SCHOLARSHIP_REVIEWER)
    bystander = person(Role.EVENT_COORDINATOR)
    listed = sign_in(office.coordinator).get(f"/api/v1/scholarship-applications/{app.pk}/review-assignments").json()
    choices = {row["user_id"] for row in listed["eligible_reviewers"]}
    assert str(spare.pk) in choices
    assert not choices & {str(bystander.pk), str(office.reviewer.pk), str(office.graduate.user.pk)}
    assert (
        sign_in(office.reviewer)
        .get(f"/api/v1/scholarship-applications/{app.pk}/review-assignments")
        .json()["eligible_reviewers"]
        == []
    )


def _assign(office: Office, app: Any, reviewer: AppUser, by: AppUser | None = None) -> Any:
    return send(
        sign_in(by or office.coordinator),
        "POST",
        f"scholarship-applications/{app.pk}/review-assignments",
        {"action": "ASSIGN", "reviewer_id": reviewer.pk},
        version=fresh(app).version,
    )


def _choices(office: Office, app: Any, user: AppUser | None = None) -> set[str]:
    path = f"/api/v1/scholarship-applications/{app.pk}/review-assignments"
    return {row["user_id"] for row in sign_in(user or office.coordinator).get(path).json()["eligible_reviewers"]}


@pytest.mark.parametrize("role", [Role.SCHOLARSHIP_COORDINATOR, Role.SYSTEM_ADMIN])
def test_nobody_assigns_themselves(office: Office, role: Role) -> None:
    office = scores_shown(office)
    app, manager = office.submitted(), person(role)
    assert str(manager.pk) not in _choices(office, app, manager)
    assert _code(_assign(office, app, manager, by=manager)) == (409, "invalid_state_transition")
    assert fresh(app).state == "SUBMITTED"
    assert str(manager.pk) in _choices(office, app)
    assert _assign(office, app, manager).status_code == 200


def test_nobody_is_asked_to_review_after_they_could_read_a_recommendation(office: Office) -> None:
    office = scores_shown(office)
    app = office.under_review()
    reads_all = person(Role.LEADERSHIP_COORDINATOR, Role.SCHOLARSHIP_REVIEWER)
    readers = (office.approver, person(Role.SYSTEM_ADMIN), reads_all)
    reviewer = person(Role.SCHOLARSHIP_REVIEWER)
    assert {str(user.pk) for user in (*readers, reviewer)} <= _choices(office, app)
    office.review(app)
    offered = _choices(office, app)
    assert str(reviewer.pk) in offered
    for reader in readers:
        assert str(reader.pk) not in offered
        assert _code(_assign(office, app, reader)) == (409, "invalid_state_transition")
    assert _assign(office, app, reviewer).status_code == 200
    changed = {"course_label": "BSc Law", "summary": REASON}
    client = sign_in(office.coordinator)
    path = f"scholarship-applications/{app.pk}"
    assert send(client, "PATCH", path, changed, version=fresh(app).version).status_code == 200
    assert _assign(office, app, office.approver).status_code == 200


def test_a_removed_approver_does_not_return_once_a_recommendation_is_in(office: Office) -> None:
    office = scores_shown(office)
    app = office.under_review()
    office.assign(app, office.approver)
    client, path = sign_in(office.coordinator), f"scholarship-applications/{app.pk}/review-assignments"
    body = {"action": "REMOVE", "reviewer_id": office.approver.pk, "reason": REASON}
    assert send(client, "POST", path, body, version=fresh(app).version).status_code == 200
    office.review(app)
    assert _code(_assign(office, app, office.approver)) == (409, "invalid_state_transition")


def test_a_graduate_who_joins_the_staff_never_works_on_their_own_case(office: Office) -> None:
    app = office.submitted()
    other = office.submitted(new_graduate())
    insider = own_record(person(Role.SCHOLARSHIP_COORDINATOR), office.graduate.id)
    with rls_transaction(SYSTEM_CONTEXT):
        held = {row.role: row for row in RoleGrant.objects.filter(user=insider)}
    client = choose(sign_in(insider), held[Role.SCHOLARSHIP_COORDINATOR.value])
    listed = {row["id"] for row in client.get("/api/v1/scholarship-applications").json()["items"]}
    assert listed == {str(other.pk)}
    assert client.get(f"/api/v1/scholarship-applications/{app.pk}").status_code == 404
    assert client.get(f"/api/v1/me/scholarship-applications/{app.pk}").status_code == 404
    own = choose(sign_in(insider), held[Role.GRADUATE.value])
    assert own.get(f"/api/v1/me/scholarship-applications/{app.pk}").status_code == 200
    body = {"cycle_id": office.cycle.pk, "graduate_id": office.graduate.id, "course_label": "BSc Law"}
    assert _code(send(client, "POST", "scholarship-applications", body)) == (403, "permission_denied")


def test_a_cycle_is_set_up_changed_and_named_once(office: Office) -> None:
    client = sign_in(office.coordinator)
    body = {"label": "Intake Z", "min_required_reviews": 2, "required_checklist_keys": ["fee_statement"]}
    created = send(client, "POST", "scholarship-cycles", body)
    assert created.status_code == 201, created.content
    assert _code(send(client, "POST", "scholarship-cycles", {"label": "  intake   z "})) == (409, "duplicate_cycle")
    backwards = {"label": "Intake Y", "opens_on": "2026-12-01", "closes_on": "2026-11-01"}
    assert _code(send(client, "POST", "scholarship-cycles", backwards)) == (400, "validation_failed")
    path = f"scholarship-cycles/{created.json()['id']}"
    changed = send(client, "PATCH", path, {"min_required_reviews": 3, "opens_on": "2026-01-05"}, version=1)
    assert changed.json()["version"] == 2, changed.content
    assert _code(send(client, "PATCH", path, {"closes_on": "2026-01-04"}, version=2)) == (400, "validation_failed")
    assert _code(send(client, "PATCH", path, {"state": "OPEN"}, version=2)) == (400, "validation_failed")
    assert _code(send(client, "PATCH", path, {"label": office.cycle.label}, version=2)) == (409, "duplicate_cycle")
    assert _code(send(client, "POST", f"{path}/state", {"action": "OPEN"}, version=2))[0] == 409
    rubric = draft_rules(ScholarshipCycle.objects.get(pk=created.json()["id"]))
    body = {"rubric_id": rubric.pk, "rubric_version": rubric.version}
    opened = send(client, "POST", f"{path}/open", body, version=2)
    assert opened.json()["state"] == "OPEN", opened.content
    late = send(client, "PATCH", path, {"min_required_reviews": 1}, version=3)
    assert _code(late) == (409, "invalid_state_transition")
    shown = client.get(f"/api/v1/{path}")
    assert shown["ETag"] == '"3"'
    assert (shown.json()["min_required_reviews"], shown.json()["opens_on"]) == (3, "2026-01-05")


@pytest.mark.usefixtures("decisions_open")
def test_award_terms_change_within_their_limits(office: Office) -> None:
    app = office.approved()
    client = sign_in(office.coordinator)
    created = send(
        client, "POST", "scholarship-awards", {"application_id": app.pk, "reason": REASON}, version=app.version
    )
    path = f"scholarship-awards/{created.json()['id']}"
    early = send(client, "POST", f"{path}/transition", {"action": "ACTIVATE", "reason": REASON}, version=1)
    assert early.json()["error"]["details"]["missing"] == ["starts_on", "ends_on", "conditions"]
    assert _code(send(client, "PATCH", path, {"amount_minor": 500}, version=1)) == (400, "validation_failed")
    assert _code(send(client, "PATCH", path, {}, version=1)) == (400, "validation_failed")
    terms = {
        "starts_on": "2026-01-01",
        "ends_on": "2026-12-31",
        "conditions": "Stay enrolled.",
        "amount_minor": 500,
        "currency": "USD",
    }
    changed = send(client, "PATCH", path, terms, version=1)
    assert changed.json()["version"] == 2, changed.content
    active = send(client, "POST", f"{path}/transition", {"action": "ACTIVATE", "reason": REASON}, version=2)
    assert active.json()["state"] == "ACTIVE"
    fixed = send(client, "PATCH", path, {"amount_minor": None, "currency": None}, version=3)
    assert _code(fixed) == (409, "invalid_state_transition")
    assert _code(send(client, "PATCH", path, {"ends_on": None}, version=3)) == (400, "validation_failed")


@pytest.mark.usefixtures("decisions_open")
def test_an_earlier_application_is_linked_only_when_finished_and_the_graduates_own(office: Office) -> None:
    earlier = office.submitted()
    later_cycle = open_cycle(office.coordinator)
    client = sign_in(office.graduate.user)

    def apply(predecessor: object) -> Any:
        return _start(office, client, cycle_id=later_cycle.pk, predecessor_application_id=predecessor)

    assert _code(apply(earlier.pk)) == (400, "validation_failed")
    assert _code(apply(office.submitted(new_graduate()).pk)) == (400, "validation_failed")
    withdrawn = send(
        client,
        "POST",
        f"me/scholarship-applications/{earlier.pk}/transition",
        {"action": "WITHDRAW", "reason": REASON},
        version=earlier.version,
    )
    assert withdrawn.status_code == 200, withdrawn.content
    linked = apply(earlier.pk)
    assert linked.status_code == 201, linked.content
    mine = f"me/scholarship-applications/{linked.json()['id']}"
    assert client.get(f"/api/v1/{mine}").json()["predecessor_application_id"] == str(earlier.pk)
    unlinked = send(client, "PATCH", mine, {"predecessor_application_id": None, "summary": REASON}, version=1)
    assert unlinked.status_code == 200, unlinked.content
    relinked = send(client, "PATCH", mine, {"predecessor_application_id": earlier.pk, "summary": REASON}, version=2)
    assert relinked.status_code == 200, relinked.content


@pytest.mark.usefixtures("decisions_open")
def test_anyone_on_the_staff_can_step_away_from_a_case_at_any_stage(office: Office) -> None:
    app = office.approved()
    office.award(app)
    leader = person(Role.LEADERSHIP_COORDINATOR)
    client, path = sign_in(leader), f"scholarship-applications/{app.pk}"
    current = fresh(app).version
    stepped = [
        send(client, "POST", f"{path}/conflict", {"reason": "We are related."}, version=current, key="step-away")
        for _ in range(2)
    ]
    assert [answer.status_code for answer in stepped] == [201, 201], stepped[0].content
    assert stepped[1]["Idempotent-Replayed"] == "true"
    assert client.get(f"/api/v1/{path}").status_code == 404
    assert client.get("/api/v1/scholarship-awards").json()["items"] == []
    award = award_of(app)
    move = {"action": "CANCEL", "reason": REASON}
    assert send(client, "POST", f"scholarship-awards/{award.pk}/transition", move, version=1).status_code == 404


@pytest.mark.usefixtures("decisions_open")
def test_an_approver_who_steps_away_cannot_decide(office: Office) -> None:
    app = office.ready()
    client, path = sign_in(office.approver), f"scholarship-applications/{app.pk}"
    assert send(client, "POST", f"{path}/conflict", {"reason": "We are related."}, version=1).status_code == 412
    stepped = send(client, "POST", f"{path}/conflict", {"reason": "We are related."}, version=app.version)
    assert stepped.status_code == 201, stepped.content
    body = {
        "outcome": "APPROVED",
        "reason": REASON,
        "case_revision": 1,
        "supporting_review_id": latest_review(app).pk,
    }
    assert send(client, "POST", f"{path}/decisions", body, version=stepped.json()["version"]).status_code == 404


def test_a_reviewer_who_steps_away_gives_up_the_assignment(office: Office) -> None:
    app = office.under_review()
    client = sign_in(office.reviewer)
    path = f"scholarship-applications/{app.pk}/conflict"
    assert send(client, "POST", path, {"reason": "We are related."}, version=app.version).status_code == 201
    assert assignment_of(app, office.reviewer).state == "CONFLICT_DECLARED"
    assert fresh(app).state == "SUBMITTED"


def test_a_coordinator_cannot_take_themselves_off_a_case_to_read_the_other_reviews(office: Office) -> None:
    office = scores_shown(office)
    app = office.under_review()
    office.assign(app, office.coordinator, by=person(Role.SCHOLARSHIP_COORDINATOR))
    office.review(app)
    client, path = sign_in(office.coordinator), f"scholarship-applications/{app.pk}"
    assert client.get(f"/api/v1/{path}").json()["reviews"] == []
    body = {"action": "REMOVE", "reviewer_id": office.coordinator.pk, "reason": REASON}
    refused = send(client, "POST", f"{path}/review-assignments", body, version=fresh(app).version)
    assert _code(refused) == (409, "invalid_state_transition")


def test_the_graduates_version_moves_only_with_what_they_can_see(office: Office) -> None:
    app = office.under_review()
    client, mine = sign_in(office.graduate.user), f"/api/v1/me/scholarship-applications/{app.pk}"
    before = client.get(mine)
    office.review(app)
    after = client.get(mine)
    assert fresh(app).state == "DECISION_READY"
    assert (after.json(), after["ETag"]) == (before.json(), before["ETag"])
    withdraw = {"action": "WITHDRAW", "reason": REASON}
    path = f"me/scholarship-applications/{app.pk}/transition"
    assert send(client, "POST", path, withdraw, version=after.json()["version"] - 1).status_code == 412
    assert send(client, "POST", path, withdraw, version=after.json()["version"]).status_code == 200


@pytest.mark.usefixtures("decisions_open")
def test_a_change_to_the_award_makes_an_open_case_page_out_of_date(office: Office) -> None:
    app = office.approved()
    award = office.award(app)
    coordinator, approver = sign_in(office.coordinator), sign_in(office.approver)
    path = f"scholarship-applications/{app.pk}"
    opened = approver.get(f"/api/v1/{path}").json()
    cancelled = send(
        coordinator,
        "POST",
        f"scholarship-awards/{award.pk}/transition",
        {"action": "CANCEL", "reason": REASON},
        version=award.version,
    )
    assert cancelled.status_code == 200, cancelled.content
    body = {"reason": REASON, "award_action": "HOLD"}
    refused = send(approver, "POST", f"{path}/reconsider", body, version=opened["version"])
    assert _code(refused) == (412, "precondition_failed")


@pytest.mark.usefixtures("decisions_open")
def test_a_reviewer_does_not_read_why_a_case_was_reopened(office: Office) -> None:
    app = office.approved()
    approver, path = sign_in(office.approver), f"scholarship-applications/{app.pk}"
    body = {"reason": "Declined before for low grades.", "award_action": "HOLD"}
    assert send(approver, "POST", f"{path}/reconsider", body, version=app.version).status_code == 200
    kinds = {
        user: {row["kind"] for row in sign_in(user).get(f"/api/v1/{path}").json()["revisions"]}
        for user in (office.coordinator, office.reviewer)
    }
    assert "RECONSIDERATION" in kinds[office.coordinator]
    assert "RECONSIDERATION" not in kinds[office.reviewer]


def test_an_application_never_follows_one_that_was_started_later(office: Office) -> None:
    first = office.apply()
    elsewhere = open_cycle(office.coordinator)
    client = sign_in(office.graduate.user)
    second = _start(office, client, cycle_id=elsewhere.pk).json()
    gone = {"action": "WITHDRAW", "reason": REASON}
    path = f"me/scholarship-applications/{second['id']}/transition"
    assert send(client, "POST", path, gone, version=1).status_code == 200
    body = {"predecessor_application_id": second["id"], "summary": REASON}
    refused = send(client, "PATCH", f"me/scholarship-applications/{first.pk}", body, version=1)
    assert _code(refused) == (400, "validation_failed")


def test_someone_who_used_to_be_the_graduate_is_refused_clearly(office: Office) -> None:
    former = link_graduate(
        person(Role.SCHOLARSHIP_COORDINATOR),
        office.graduate.id,
        valid_from=timezone.now() - timedelta(days=2),
        valid_until=timezone.now() - timedelta(days=1),
    )
    body = {"cycle_id": office.cycle.pk, "graduate_id": office.graduate.id, "course_label": "BSc Law"}
    refused = send(sign_in(former), "POST", "scholarship-applications", body)
    assert _code(refused) == (403, "permission_denied")


def test_a_recommendation_by_someone_since_linked_to_the_graduate_no_longer_counts(office: Office) -> None:
    app = office.ready()
    link_graduate(office.reviewer, office.graduate.id)
    shown = sign_in(office.approver).get(f"/api/v1/scholarship-applications/{app.pk}").json()
    assert [review["is_current"] for review in shown["reviews"]] == [False]


def test_a_records_steward_reads_the_case_without_the_reviewers_notes(office: Office) -> None:
    app = office.ready()
    path = f"/api/v1/scholarship-applications/{app.pk}"
    shown = sign_in(person(Role.RECORDS_STEWARD)).get(path)
    assert (shown.status_code, shown.json()["state"], shown.json()["reviews"]) == (200, "DECISION_READY", [])
    assert len(sign_in(office.coordinator).get(path).json()["reviews"]) == 1

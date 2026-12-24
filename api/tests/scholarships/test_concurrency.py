"""Rules that must hold when requests arrive together. Every task has its own connection and one starting line."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial

import pytest
from django.utils import timezone

from apps.identity.domain.roles import Role
from apps.identity.models import RoleGrant
from apps.identity.services import grants
from apps.platform.services.audit import verify_audit_chain
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.scholarships.domain.enums import (
    AwardCommand,
    CycleCommand,
    DecisionOutcome,
    ReconsiderationAwardAction,
)
from apps.scholarships.models import (
    AwardTransition,
    ScholarshipApplication,
    ScholarshipAward,
    ScholarshipDecision,
    ScholarshipReview,
)
from apps.scholarships.services import applications, awards, cycles
from tests.scholarships.support import (
    REASON,
    Office,
    award_of,
    fresh,
    match,
    new_graduate,
    new_office,
    person,
    run_together,
)

pytestmark = [
    pytest.mark.production_database,
    pytest.mark.security_race,
    pytest.mark.django_db(transaction=True),
    pytest.mark.usefixtures("production_database", "decisions_open"),
]
ROUNDS = 3


@pytest.fixture
def office(transactional_db: None) -> Office:
    return new_office()


def _count(model: type, **where: object) -> int:
    with rls_transaction(SYSTEM_CONTEXT):
        return int(model.objects.filter(**where).count())  # type: ignore[attr-defined]


def _chain_holds() -> None:
    assert verify_audit_chain()[1] is None


def test_reviewing_and_deciding_at_once_never_both_happen(office: Office) -> None:
    for _ in range(ROUNDS):
        app = office.under_review(new_graduate())
        office.assign(app, office.approver)
        office.review(app)
        outcomes = run_together([partial(office.review, app, office.approver), partial(office.decide, app)])
        assert outcomes.count("ok") == 1, outcomes
        reviewed = _count(ScholarshipReview, application=app, reviewer=office.approver)
        assert reviewed + _count(ScholarshipDecision, application=app) == 1
    _chain_holds()


def test_a_changed_case_and_a_decision_on_the_old_one(office: Office) -> None:
    for _ in range(ROUNDS):
        app = office.ready(new_graduate())
        revise = partial(
            applications.revise_application,
            office.coordinator,
            app.pk,
            {"course_label": "BSc Midwifery"},
            as_graduate=False,
            summary=REASON,
            expected=match(app.version),
            now=timezone.now(),
        )
        assert run_together([revise, partial(office.decide, app)]).count("ok") == 1
        after = fresh(app)
        if after.state == "APPROVED":
            assert after.course_label == app.course_label
        else:
            assert (after.state, _count(ScholarshipDecision, application=app)) == ("UNDER_REVIEW", 0)


def test_two_decisions_at_once_leave_one(office: Office) -> None:
    app = office.ready()
    other = Office(
        office.coordinator, office.reviewer, person(Role.SCHOLARSHIP_APPROVER), office.graduate, office.cycle
    )
    outcomes = run_together([partial(office.decide, app), partial(other.decide, app, DecisionOutcome.DECLINED)])
    assert outcomes.count("ok") == 1, outcomes
    assert _count(ScholarshipDecision, application=app) == 1


def test_five_awards_at_once_leave_one(office: Office) -> None:
    app = office.approved()
    outcomes = run_together([partial(office.award, app)] * 5)
    # Whoever waits finds the case already changed by the award.
    assert sorted(outcomes) == ["PreconditionFailedError"] * 4 + ["ok"]
    assert _count(ScholarshipAward, application=app) == _count(AwardTransition, award__application=app) == 1


def test_ten_applications_at_once_leave_one(office: Office) -> None:
    def apply_as_staff() -> None:
        applications.create_application(
            office.coordinator,
            as_graduate=False,
            cycle_id=office.cycle.pk,
            graduate_id=office.graduate.id,
            course_label="BSc Law",
            now=timezone.now(),
        )

    outcomes = run_together([partial(office.apply), apply_as_staff] * 5)
    assert sorted(outcomes) == ["DuplicateApplicationError"] * 9 + ["ok"]
    assert _count(ScholarshipApplication, cycle=office.cycle) == 1


def test_reopening_a_decision_while_the_award_moves(office: Office) -> None:
    for _ in range(ROUNDS):
        app = office.approved(new_graduate())
        award = office.award(app)
        app = fresh(app)
        moves: list[Callable[[], object]] = [
            partial(
                applications.reconsider_application,
                office.approver,
                app.pk,
                reason=REASON,
                award_action=ReconsiderationAwardAction.HOLD,
                expected=match(app.version),
                now=timezone.now(),
            ),
            partial(
                awards.transition_award,
                office.coordinator,
                award.pk,
                AwardCommand.ACTIVATE,
                reason=REASON,
                expected=match(award.version),
                now=timezone.now(),
            ),
        ]
        outcomes = run_together(moves)
        assert sorted(outcomes) == ["PreconditionFailedError", "ok"], outcomes
        after = award_of(app)
        if outcomes[0] == "ok":
            assert (after.state, after.hold_kind, after.pre_hold_state) == (
                "ON_HOLD",
                "RECONSIDERATION",
                "PENDING_ACTIVATION",
            )
        else:
            assert (after.state, fresh(app).state) == ("ACTIVE", "APPROVED")
    _chain_holds()


def test_closing_a_cycle_while_people_apply(office: Office) -> None:
    applicants = [new_graduate() for _ in range(4)]
    close = partial(
        cycles.transition_cycle,
        office.coordinator,
        office.cycle.pk,
        CycleCommand.CLOSE,
        expected=match(office.cycle.version),
        now=timezone.now(),
    )
    outcomes = run_together([close, *(partial(office.apply, applicant) for applicant in applicants)])
    assert outcomes[0] == "ok", outcomes
    assert set(outcomes[1:]) <= {"ok", "CycleClosedError"}
    assert _count(ScholarshipApplication, cycle=office.cycle) == outcomes[1:].count("ok")


def test_losing_access_while_deciding(office: Office) -> None:
    admin = person(Role.SYSTEM_ADMIN)
    for _ in range(ROUNDS):
        approver = person(Role.SCHOLARSHIP_APPROVER)
        app = office.ready(new_graduate())
        desk = Office(office.coordinator, office.reviewer, approver, office.graduate, office.cycle)
        with rls_transaction(SYSTEM_CONTEXT):
            held = RoleGrant.objects.get(user=approver)
        outcomes = run_together([partial(grants.revoke_role_grant, admin, held.pk, REASON), partial(desk.decide, app)])
        assert outcomes[0] == "ok", outcomes
        assert outcomes[1] in ("ok", "AuthRequiredError", "PermissionDeniedError")
        assert _count(ScholarshipDecision, application=app) == int(outcomes[1] == "ok")

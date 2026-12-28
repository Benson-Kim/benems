"""Rules that must hold when requests arrive together. Every task has its own connection and one starting line."""

from __future__ import annotations

import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import replace
from functools import partial
from types import ModuleType
from typing import Any

import pytest
from django.utils import timezone

from apps.identity.domain.roles import Role
from apps.identity.models import AppUser, RoleGrant
from apps.identity.services import grants
from apps.platform.services.audit import verify_audit_chain
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.scholarships.domain.enums import (
    ApplicationCommand,
    AwardCommand,
    CycleCommand,
    DecisionOutcome,
    ReconsiderationAwardAction,
)
from apps.scholarships.models import (
    AwardTransition,
    BeneficiaryFactAttestation,
    EligibilityContestRequest,
    RubricVersion,
    ScholarshipApplication,
    ScholarshipAward,
    ScholarshipCycle,
    ScholarshipDecision,
    ScholarshipReview,
)
from apps.scholarships.services import (
    applications,
    attestations,
    awards,
    contests,
    cycles,
    evaluations,
    reviews,
    rubrics,
)
from tests.scholarships.support import (
    ASSESSMENT,
    NEED,
    PARAMETERS,
    REASON,
    STRICTER,
    Office,
    amend,
    approve_change,
    attest,
    award_of,
    draft_rules,
    evaluations_of,
    fresh,
    match,
    new_cycle,
    new_graduate,
    new_office,
    open_cycle,
    person,
    run_together,
    scores_shown,
    set_status,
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
    office = scores_shown(office)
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


def _coordinator() -> AppUser:
    return person(Role.SCHOLARSHIP_COORDINATOR)


def _versions(cycle_id: uuid.UUID) -> list[RubricVersion]:
    with rls_transaction(SYSTEM_CONTEXT):
        return list(RubricVersion.objects.filter(cycle=cycle_id).order_by("version_number"))


def _cycle(cycle_id: uuid.UUID) -> ScholarshipCycle:
    with rls_transaction(SYSTEM_CONTEXT):
        return ScholarshipCycle.objects.get(pk=cycle_id)


def _opening(cycle: ScholarshipCycle, rubric: RubricVersion, by: AppUser) -> Callable[[], object]:
    return partial(
        rubrics.open_cycle,
        by,
        cycle.pk,
        rubric_id=rubric.pk,
        rubric_version=rubric.version,
        expected=match(cycle.version),
        now=timezone.now(),
    )


def test_two_people_opening_a_cycle_at_once(office: Office) -> None:
    openers = [_coordinator(), _coordinator()]
    for _ in range(ROUNDS):
        cycle = new_cycle(office.coordinator)
        rubric = draft_rules(cycle)
        outcomes = run_together([_opening(cycle, rubric, opener) for opener in openers])
        assert sorted(outcomes) == ["PreconditionFailedError", "ok"], outcomes
        opened = _cycle(cycle.pk)
        assert (opened.state, opened.opened_by_id) == ("OPEN", openers[outcomes.index("ok")].pk)
        assert [version.status for version in _versions(cycle.pk)] == ["frozen"]
    _chain_holds()


def test_a_cycle_never_opens_on_rules_edited_at_the_same_moment(office: Office) -> None:
    opener, editor = _coordinator(), _coordinator()
    for _ in range(ROUNDS):
        cycle = new_cycle(office.coordinator)
        rubric = draft_rules(cycle)
        edit = partial(
            rubrics.edit_draft,
            editor,
            cycle.pk,
            STRICTER,
            dpia_reference_code=ASSESSMENT,
            expected=match(rubric.version),
            now=timezone.now(),
        )
        outcomes = run_together([_opening(cycle, rubric, opener), edit])
        assert outcomes in (["ok", "RubricSettledError"], ["StaleCaseError", "ok"]), outcomes
        was_opened = outcomes[0] == "ok"
        [after] = _versions(cycle.pk)
        assert _cycle(cycle.pk).state == ("OPEN" if was_opened else "DRAFT")
        assert after.rules_sha256 == (rubric.rules_sha256 if was_opened else STRICTER.digest)


def test_two_people_approving_a_change_at_once(office: Office) -> None:
    app = office.submitted()
    row = amend(office, _coordinator())
    outcomes = run_together([partial(approve_change, office, _coordinator(), row) for _ in range(2)])
    assert sorted(outcomes) == ["PreconditionFailedError", "ok"], outcomes
    assert [version.status for version in _versions(office.cycle.pk)] == ["superseded", "frozen"]
    assert [made.evaluation_sequence for made in evaluations_of(app)] == [1, 2]
    _chain_holds()


def test_two_changes_to_the_same_rules_approved_at_once(office: Office) -> None:
    app = office.submitted()
    another = rubrics.Rules({"op": "exists", "fact": "beneficiary.status"}, list(PARAMETERS))
    changes = [amend(office, _coordinator()), amend(office, _coordinator(), another)]
    outcomes = run_together([partial(approve_change, office, _coordinator(), row) for row in changes])
    assert sorted(outcomes) == ["ConflictError", "ok"], outcomes
    versions = _versions(office.cycle.pk)
    assert [version.status for version in versions] == ["superseded", "frozen"]
    assert versions[1].amendment_id == changes[outcomes.index("ok")].pk
    assert [made.rubric_version_id for made in evaluations_of(app)] == [version.pk for version in versions]


def test_applications_sent_while_a_change_is_approved_end_under_the_new_rules(office: Office) -> None:
    graduates = [new_graduate() for _ in range(3)]
    drafts = [office.apply(graduate) for graduate in graduates]
    row = amend(office, _coordinator())
    sends = [_sending(graduate.user, app) for graduate, app in zip(graduates, drafts, strict=True)]
    assert run_together([partial(approve_change, office, _coordinator(), row), *sends]) == ["ok"] * 4
    in_force = _cycle(office.cycle.pk).active_rubric_version_id
    for app in drafts:
        assert evaluations_of(app)[-1].rubric_version_id == in_force


def _sending(user: AppUser, app: ScholarshipApplication) -> Callable[[], object]:
    return partial(
        applications.transition_application,
        user,
        app.pk,
        ApplicationCommand.SUBMIT,
        as_graduate=True,
        expected=match(app.version),
        now=timezone.now(),
    )


@pytest.mark.parametrize(
    ("module", "step", "attests_first"),
    [(evaluations, "resolve_facts", False), (attestations, "_lock_open_cases", True)],
)
def test_a_fact_attested_while_an_application_is_sent_counts(
    office: Office, monkeypatch: pytest.MonkeyPatch, module: ModuleType, step: str, attests_first: bool
) -> None:
    """The first request pauses between reading and saving, which is when the second one arrives."""
    office = replace(office, cycle=open_cycle(office.coordinator, NEED))
    app = office.apply()
    reached = threading.Event()
    real = getattr(module, step)

    def pause(*args: object, **named: object) -> object:
        found = real(*args, **named)
        if not reached.is_set():
            reached.set()
            time.sleep(1)
        return found

    def follow(task: Callable[[], object]) -> None:
        assert reached.wait(timeout=20)
        task()

    monkeypatch.setattr(module, step, pause)
    first, second = _sending(office.graduate.user, app), partial(attest, office.coordinator, office.graduate.id)
    if attests_first:
        first, second = second, first
    assert run_together([first, partial(follow, second)]) == ["ok", "ok"]
    assert evaluations_of(app)[-1].gate_outcome == "ELIGIBLE"


def test_a_request_and_a_decision_at_once_leave_no_request_that_can_change_nothing(office: Office) -> None:
    for _ in range(ROUNDS):
        graduate = new_graduate()
        set_status(graduate.id, "Inactive")
        app = office.ready(graduate)
        ask = partial(
            contests.submit_contest,
            graduate.user,
            app.pk,
            evaluation_id=evaluations_of(app)[-1].pk,
            reasons=["RECORD_STATUS"],
            statement="My record is out of date",
            now=timezone.now(),
        )
        outcomes = run_together([ask, partial(office.decide, app, DecisionOutcome.DECLINED)])
        asked = _count(EligibilityContestRequest, application=app)
        decided = _count(ScholarshipDecision, application=app)
        assert outcomes.count("ok") == asked + decided >= 1, outcomes
    _chain_holds()


def test_a_conflict_declared_while_a_fact_is_attested_keeps_one_of_them_out(
    office: Office, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stepping away takes hold of the case first, so the fact waits for it and is then refused."""
    office = replace(office, cycle=open_cycle(office.coordinator, NEED))
    app, relative = office.submitted(), _coordinator()
    reached = threading.Event()
    real = attestations._lock_open_cases

    def pause(*args: Any) -> object:
        reached.set()
        time.sleep(1)
        return real(*args)

    def step_away() -> None:
        assert reached.wait(timeout=20)
        reviews.recuse_self(relative, app.pk, reason=REASON, expected=match(app.version), now=timezone.now())

    monkeypatch.setattr(attestations, "_lock_open_cases", pause)
    outcomes = run_together([partial(attest, relative, office.graduate.id), step_away])
    assert outcomes.count("ok") == 1, outcomes
    assert _count(BeneficiaryFactAttestation, attested_by=relative) == 0

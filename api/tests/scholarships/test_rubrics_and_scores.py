"""Rules written by one person and put in force by another, and who reads what they lead to."""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import date, timedelta
from typing import Any, cast

import pytest
from django.db import IntegrityError, connection, transaction
from django.db.models import F
from django.db.utils import DatabaseError
from django.utils import timezone

from apps.beneficiaries.models import Beneficiary, MajorityTransitionCase
from apps.beneficiaries.services.sealed_text import seal_text
from apps.identity.domain.roles import Role
from apps.identity.models import AppUser, RoleGrant
from apps.platform.domain.errors import DomainError
from apps.platform.services.paging import Page
from apps.platform.services.personal_data import ERASED_TEXT
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.retention.models import LegalHold
from apps.retention.services.subject_keys import SubjectTextSealer, destroy_subject_key
from apps.scholarships.adapters.fact_sources import FactSubject, resolve_facts
from apps.scholarships.domain.enums import (
    ApplicationCommand,
    AwardCommand,
    ChecklistStatus,
    ContestState,
    DecisionOutcome,
    ReconsiderationAwardAction,
    ScoreVisibility,
)
from apps.scholarships.domain.errors import InvalidTransitionError
from apps.scholarships.domain.facts import Fact, Facts
from apps.scholarships.domain.rubric import GateOutcome
from apps.scholarships.models import (
    ApplicationFactSnapshot,
    BeneficiaryFactAttestation,
    EligibilityContestRequest,
    EligibilityEvaluation,
    ReviewAssignment,
    RubricAmendmentRequest,
    RubricVersion,
    ScholarshipApplication,
    ScholarshipAward,
    ScholarshipCycle,
    ScholarshipDecision,
    ScholarshipReview,
)
from apps.scholarships.services import (
    amendments,
    applications,
    awards,
    cohorts,
    contests,
    queries,
    replays,
    reviews,
    rubrics,
    shortlist,
)
from apps.scholarships.services.case_text import seal
from apps.scholarships.services.evaluations import ResultDetails, canonical, salted_digest
from apps.surveys.domain.definition import Definition
from apps.surveys.models import SurveySubmission
from tests.conftest import as_probe, context_of, grant, sign_in
from tests.scholarships.support import (
    ASSESSMENT,
    GATES,
    NEED,
    PARAMETERS,
    REASON,
    RULES,
    Graduate,
    Office,
    add_conflict,
    amend,
    approve_change,
    attest,
    draft_rules,
    evaluations_of,
    fresh,
    latest_review,
    link_graduate,
    match,
    merge,
    new_cycle,
    new_graduate,
    open_cycle,
    person,
    record,
    scores_shown,
    send,
    set_status,
)
from tests.surveys.support import World, choice, definition, new_world
from tests.workspaces.support import committee, member, seat

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("production_database", "probe_role", "decisions_open")]
EVERYTHING = Page(0, 100)


def _code(work: Callable[[], object]) -> str:
    with pytest.raises(DomainError) as refused:
        work()
    return refused.value.code


def _refused(work: Callable[[], object], words: str) -> None:
    with pytest.raises(DatabaseError, match=words), transaction.atomic(), rls_transaction(SYSTEM_CONTEXT):
        work()


def _coordinator() -> AppUser:
    return person(Role.SCHOLARSHIP_COORDINATOR)


def _readable(user: AppUser) -> set[uuid.UUID]:
    """The applications whose scores the database itself gives this person, connected as the application is."""
    with as_probe(context_of(user)):
        return set(EligibilityEvaluation.objects.values_list("application_id", flat=True))


def _shortlist(user: AppUser, cycle: ScholarshipCycle) -> shortlist.Shortlist:
    return shortlist.list_shortlist(user, cycle.pk, EVERYTHING, now=timezone.now())


# --- Opening --------------------------------------------------------------------------------------


def test_nobody_opens_a_cycle_on_rules_they_wrote() -> None:
    author, editor, opener = _coordinator(), _coordinator(), _coordinator()
    cycle = new_cycle(opener)
    rubric = draft_rules(cycle, by=author)
    rubric = rubrics.edit_draft(
        editor, cycle.pk, RULES, dpia_reference_code=ASSESSMENT, expected=match(rubric.version), now=timezone.now()
    )

    def open_as(user: AppUser, version: int = rubric.version) -> ScholarshipCycle:
        return rubrics.open_cycle(
            user,
            cycle.pk,
            rubric_id=rubric.pk,
            rubric_version=version,
            expected=match(cycle.version),
            now=timezone.now(),
        )

    assert _code(lambda: open_as(author)) == "second_person_required"
    assert _code(lambda: open_as(editor)) == "second_person_required"
    assert _code(lambda: open_as(opener, 1)) == "stale_version"
    opened = open_as(opener)
    assert (opened.state, opened.active_rubric_version_id, opened.opened_by_id) == ("OPEN", rubric.pk, opener.pk)
    assert _code(lambda: draft_rules(cycle)) == "rubric_settled"
    with rls_transaction(SYSTEM_CONTEXT):
        assert RubricVersion.objects.get(pk=rubric.pk).status == "frozen"


def test_a_cycle_needs_an_assessment_and_only_one_draft() -> None:
    author, opener = _coordinator(), _coordinator()
    cycle = new_cycle(opener)
    rubric = rubrics.draft_rubric(author, cycle.pk, RULES, dpia_reference_code="", now=timezone.now())
    assert _code(lambda: draft_rules(cycle)) == "duplicate_rubric_draft"
    assert (
        _code(
            lambda: rubrics.open_cycle(
                opener,
                cycle.pk,
                rubric_id=rubric.pk,
                rubric_version=1,
                expected=match(cycle.version),
                now=timezone.now(),
            )
        )
        == "validation_failed"
    )


def test_the_database_keeps_settled_rules_and_opening_as_they_are(office: Office) -> None:
    cycle_id, author = office.cycle.pk, _coordinator()
    rubric = RubricVersion.objects.filter(cycle=cycle_id)
    cycle = ScholarshipCycle.objects.filter(pk=cycle_id)
    _refused(lambda: rubric.update(rules_sha256="0" * 64), "settled rules never change")
    _refused(lambda: rubric.update(status="draft", frozen_at=None, frozen_by=None), "settled rules never change")
    _refused(
        lambda: cycle.update(
            score_visibility_policy=ScoreVisibility.VISIBLE_TO_ASSIGNED_REVIEWERS.value, version=F("version") + 1
        ),
        "settles when a cycle opens",
    )
    _refused(lambda: cycle.update(opened_by=author, version=F("version") + 1), "never changes")
    waiting = new_cycle(author)
    draft_rules(waiting)
    other = ScholarshipCycle.objects.filter(pk=waiting.pk)
    _refused(
        lambda: other.update(state="OPEN", version=F("version") + 1),
        "a cycle opens with rules",
    )


@pytest.mark.parametrize("key", ["beneficiary.welfare_flag", "safeguarding.tier", "beneficiary.full_name"])
def test_a_fact_outside_the_catalog_is_refused_by_the_api_and_the_database(key: str) -> None:
    coordinator = _coordinator()
    cycle = new_cycle(coordinator)
    gates = {"op": "and", "args": [GATES, {"op": "not", "arg": {"op": "exists", "fact": key}}]}
    body = {"gates": gates, "parameters": PARAMETERS}
    refused = send(sign_in(coordinator), "POST", f"scholarship-cycles/{cycle.pk}/rubrics", body)
    assert (refused.status_code, refused.json()["error"]["code"]) == (400, "unknown_fact")
    draft_rules(cycle)
    draft = RubricVersion.objects.filter(cycle=cycle)
    _refused(lambda: draft.update(gates_ast_json=gates), "rules use listed facts")
    wrong = [{**PARAMETERS[0], "fact": key}]
    _refused(lambda: draft.update(parameters_json=wrong), "rules use listed facts")
    _refused(lambda: draft.update(parameters_json=[{**PARAMETERS[0], "weight_bps": 9999}]), "add up to 10000")


# --- Evaluations and snapshots --------------------------------------------------------------------


def test_sending_an_application_keeps_a_score_and_no_readable_fact(office: Office) -> None:
    assert evaluations_of(office.apply(new_graduate())) == []
    app = office.submitted()
    [made] = evaluations_of(app)
    assert (made.gate_outcome, made.total_score_bps, made.evaluation_sequence) == ("ELIGIBLE", 2000, 1)
    [row] = _shortlist(office.coordinator, office.cycle).items
    assert row.details == ResultDetails(
        reasons=[],
        scores=[
            {
                "param_id": "documents",
                "points_bps": 2000,
                "weight_bps": 10000,
                "missing_policy_applied": None,
                "reason_code": "SCORED",
            }
        ],
    )
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT to_jsonb(s)::text FROM scholarships_applicationfactsnapshot s "
            "UNION ALL SELECT to_jsonb(e)::text FROM scholarships_eligibilityevaluation e"
        )
        stored = " ".join(row[0] for row in cursor.fetchall())
    assert made.fact_snapshot.sealed_inputs_token.startswith("gAAAA")
    assert not any(word in stored for word in ("Active", "beneficiary.", "documents", "hash_nonce", "SCORED"))


def test_kept_results_never_change_and_hold_no_readable_text(office: Office) -> None:
    app = office.submitted()
    [made] = evaluations_of(app)
    snapshots = ApplicationFactSnapshot.objects.filter(application=app)
    evaluations = EligibilityEvaluation.objects.filter(application=app)
    _refused(lambda: snapshots.update(inputs_commitment_sha256="0" * 64), "")
    _refused(lambda: evaluations.update(total_score_bps=1), "")
    _refused(lambda: evaluations.delete(), "")

    def snapshot(token: str) -> ApplicationFactSnapshot:
        return ApplicationFactSnapshot.objects.create(
            application=app,
            revision=app.current_revision,
            rubric_version=made.rubric_version,
            sealed_inputs_token=token,
            inputs_commitment_sha256="0" * 64,
        )

    def another(**fields: Any) -> None:
        values = {
            "application": app,
            "revision": app.current_revision,
            "rubric_version": made.rubric_version,
            "fact_snapshot": snapshot(made.fact_snapshot.sealed_inputs_token),
            "evaluation_sequence": 2,
            "gate_outcome": "ELIGIBLE",
            "total_score_bps": 0,
            "verified_parameter_count": 0,
            "sealed_details": made.sealed_details,
            "submitted_at": made.submitted_at,
        }
        EligibilityEvaluation.objects.create(**{**values, **fields})

    _refused(lambda: snapshot('{"facts": {}}'), "snapshot_sealed")
    for text in ("Lives alone", ""):
        _refused(lambda text=text: another(sealed_details=text), "evaluation_text_sealed")  # type: ignore[misc]
    _refused(lambda: another(evaluation_sequence=3), "follow one another")


# --- Who reads scores -----------------------------------------------------------------------------


def test_a_reviewer_reads_scores_only_after_recommending(office: Office) -> None:
    app = office.under_review()
    assert _readable(office.reviewer) == set()
    waiting = _shortlist(office.reviewer, office.cycle)
    assert (waiting.items, waiting.awaiting_my_review) == ([], 1)
    office.review(app)
    assert _readable(office.reviewer) == {app.pk}
    done = _shortlist(office.reviewer, office.cycle)
    assert ([row.evaluation.application_id for row in done.items], done.awaiting_my_review) == ([app.pk], 0)
    settled = office.under_review(new_graduate())
    assert _shortlist(office.reviewer, office.cycle).awaiting_my_review == 1
    applications.transition_application(
        office.coordinator,
        settled.pk,
        ApplicationCommand.WITHDRAW,
        reason=REASON,
        as_graduate=False,
        expected=match(settled.version),
        now=timezone.now(),
    )
    assert _shortlist(office.reviewer, office.cycle).awaiting_my_review == 0
    # A material change starts the judging again, and closes the score until they recommend again.
    applications.revise_application(
        office.coordinator,
        app.pk,
        {"course_label": "BSc Law"},
        as_graduate=False,
        summary=REASON,
        declared_material=True,
        expected=match(fresh(app).version),
        now=timezone.now(),
    )
    assert _readable(office.reviewer) == set()


def _staff_later(user: AppUser, role: Role = Role.SCHOLARSHIP_COORDINATOR) -> AppUser:
    """Someone who already reviews and is given another role, which they are acting in."""
    with rls_transaction(SYSTEM_CONTEXT):
        RoleGrant.objects.filter(user=user).update(revoked_at=timezone.now(), revoked_by=user)
    grant(user, role)
    return AppUser.objects.get(pk=user.pk)


def test_a_reviewer_who_becomes_a_coordinator_stays_blind(office: Office) -> None:
    app = office.under_review()
    second = _staff_later(office.reviewer)
    assert _readable(second) == set()
    office.review(app, second)
    assert _readable(second) == {app.pk}


@pytest.mark.parametrize(
    "visibility", [ScoreVisibility.BLIND_UNTIL_RECOMMENDATION_SUBMITTED, ScoreVisibility.COORDINATOR_TRIAGE_ONLY]
)
def test_nobody_is_asked_to_review_after_they_could_read_the_score(office: Office, visibility: ScoreVisibility) -> None:
    office = replace(office, cycle=open_cycle(office.coordinator, visibility=visibility))
    app = office.submitted()
    lost_access = _staff_later(_coordinator(), Role.SCHOLARSHIP_REVIEWER)
    readers = (_coordinator(), office.approver, person(Role.SYSTEM_ADMIN), lost_access)
    offered = queries.list_assignments(office.coordinator, app.pk, now=timezone.now()).eligible_reviewers
    assert {office.reviewer.pk} <= {row.user_id for row in offered}
    assert not {reader.pk for reader in readers} & {row.user_id for row in offered}
    context = context_of(office.coordinator)
    for reader in readers:
        assert _code(lambda reader=reader: office.assign(app, reader)) == "invalid_state_transition"  # type: ignore[misc]
        row = ReviewAssignment(
            application=app, reviewer=reader, assigned_by=office.coordinator, assigned_at=timezone.now()
        )
        with (
            pytest.raises(DatabaseError, match="whose score they may have read"),
            transaction.atomic(),
            as_probe(context.as_system()),
        ):
            row.save(force_insert=True)


def test_a_reviewer_taken_off_a_case_does_not_return_once_they_could_read_the_score(office: Office) -> None:
    app = office.under_review()
    second = _staff_later(office.reviewer, Role.SCHOLARSHIP_APPROVER)
    reviews.remove_reviewer(
        office.coordinator, app.pk, second.pk, reason=REASON, expected=match(fresh(app).version), now=timezone.now()
    )
    assert _readable(second) == {app.pk}
    assert _code(lambda: office.assign(app, second)) == "invalid_state_transition"


def _ask_and_record(office: Office, app: ScholarshipApplication) -> None:
    """Two changes to a case that leave what reviewers judge as it was."""
    for command in (ApplicationCommand.REQUEST_INFORMATION, ApplicationCommand.RECORD_INFORMATION):
        applications.transition_application(
            office.coordinator,
            app.pk,
            command,
            reason=REASON,
            as_graduate=False,
            expected=match(fresh(app).version),
            now=timezone.now(),
        )


def _change_course(office: Office, app: ScholarshipApplication) -> None:
    applications.revise_application(
        office.coordinator,
        app.pk,
        {"course_label": "BSc Law"},
        as_graduate=False,
        summary=REASON,
        expected=match(fresh(app).version),
        now=timezone.now(),
    )


def _remove(office: Office, app: ScholarshipApplication, reviewer: AppUser) -> None:
    reviews.remove_reviewer(
        office.coordinator, app.pk, reviewer.pk, reason=REASON, expected=match(fresh(app).version), now=timezone.now()
    )


def test_a_recommendation_stands_until_what_was_judged_changes(office: Office) -> None:
    app = office.ready()
    first = latest_review(app)
    assert _readable(office.reviewer) == {app.pk}
    _ask_and_record(office, app)
    assert fresh(app).current_revision > first.revision_number
    assert _code(lambda: office.review(app)) == "review_locked"
    another = ScholarshipReview(
        assignment_id=first.assignment_id,
        application=app,
        reviewer=office.reviewer,
        revision_number=fresh(app).current_revision,
        recommendation="DECLINE",
        rationale=seal(app, REASON),
        supersedes=first,
    )
    with (
        pytest.raises(DatabaseError, match="until what was judged changes"),
        transaction.atomic(),
        as_probe(context_of(office.reviewer)),
    ):
        another.save(force_insert=True)
    _change_course(office, app)
    assert office.review(app).supersedes_id == first.pk


def test_whoever_recommended_and_was_taken_off_a_case_does_not_return(office: Office) -> None:
    app = office.ready()
    _remove(office, app, office.reviewer)
    _change_course(office, app)
    offered = queries.list_assignments(office.coordinator, app.pk, now=timezone.now()).eligible_reviewers
    assert office.reviewer.pk not in {row.user_id for row in offered}
    assert _code(lambda: office.assign(app)) == "invalid_state_transition"
    with (
        pytest.raises(DatabaseError, match="whose score they may have read"),
        transaction.atomic(),
        as_probe(context_of(office.coordinator).as_system()),
    ):
        ReviewAssignment.objects.filter(application=app, reviewer=office.reviewer).update(
            state="ASSIGNED",
            assigned_by=office.coordinator,
            assigned_at=timezone.now(),
            removed_at=None,
            removed_by=None,
            removal_reason="",
            version=F("version") + 1,
        )


def test_a_reviewer_who_never_recommended_can_return(office: Office) -> None:
    app = office.under_review()
    _remove(office, app, office.reviewer)
    assert office.assign(app).state == "ASSIGNED"


def test_a_cycle_that_shows_its_scores_takes_a_reviewer_back(office: Office) -> None:
    office = scores_shown(office)
    app = office.ready()
    _remove(office, app, office.reviewer)
    assert office.assign(app).state == "ASSIGNED"


@pytest.mark.parametrize(
    ("visibility", "role", "marked"),
    [
        (ScoreVisibility.BLIND_UNTIL_RECOMMENDATION_SUBMITTED, None, True),
        (ScoreVisibility.COORDINATOR_TRIAGE_ONLY, None, False),
        (ScoreVisibility.COORDINATOR_TRIAGE_ONLY, Role.SCHOLARSHIP_COORDINATOR, True),
        (ScoreVisibility.VISIBLE_TO_ASSIGNED_REVIEWERS, None, False),
    ],
)
def test_approvers_are_told_which_recommendation_followed_a_score(
    office: Office, visibility: ScoreVisibility, role: Role | None, marked: bool
) -> None:
    office = replace(office, cycle=open_cycle(office.coordinator, visibility=visibility))
    app = office.ready()
    reviewer = _staff_later(office.reviewer, role) if role else office.reviewer
    assert (_readable(reviewer) == {app.pk}) is (visibility != ScoreVisibility.COORDINATOR_TRIAGE_ONLY or marked)
    _change_course(office, app)
    office.review(app, reviewer)
    shown = sign_in(office.approver).get(f"/api/v1/scholarship-applications/{app.pk}").json()["reviews"]
    assert [row["may_follow_a_score"] for row in shown] == [marked, False]


@pytest.mark.parametrize(
    ("visibility", "before", "after", "approver"),
    [
        (ScoreVisibility.VISIBLE_TO_ASSIGNED_REVIEWERS, True, True, True),
        (ScoreVisibility.BLIND_UNTIL_RECOMMENDATION_SUBMITTED, False, True, True),
        (ScoreVisibility.COORDINATOR_TRIAGE_ONLY, False, False, False),
    ],
)
def test_each_cycle_says_who_reads_its_scores(
    office: Office, visibility: ScoreVisibility, before: bool, after: bool, approver: bool
) -> None:
    office = replace(office, cycle=open_cycle(office.coordinator, visibility=visibility))
    app = office.under_review()
    assert (_readable(office.reviewer) == {app.pk}) is before
    office.review(app)
    assert (_readable(office.reviewer) == {app.pk}) is after
    assert (_readable(office.approver) == {app.pk}) is approver
    assert _readable(office.coordinator) == {app.pk}


def test_a_committees_cycle_is_read_by_its_members_alone(office: Office) -> None:
    place = committee()
    office = replace(office, cycle=open_cycle(office.coordinator, owner_committee_id=place.pk))
    app = office.submitted()
    insider = _coordinator()
    assert _readable(insider) == set()
    acting_as = context_of(insider)
    seat(insider, place)
    with as_probe(acting_as):
        assert [row.application_id for row in EligibilityEvaluation.objects.all()] == [app.pk]
    # A seat alone opens nothing: scores also need a place on the scholarship staff.
    assert _readable(member(place)) == set()
    elsewhere = _coordinator()
    acting_elsewhere = context_of(elsewhere)
    seat(elsewhere, committee())
    with as_probe(acting_elsewhere):
        assert EligibilityEvaluation.objects.count() == 0


def test_nobody_else_reads_scores(office: Office) -> None:
    app = office.submitted()
    for stranger in (
        office.graduate.user,
        person(Role.RECORDS_STEWARD),
        person(Role.SCHOLARSHIP_REVIEWER),
        person(Role.EVENT_COORDINATOR),
        person(),
    ):
        assert _readable(stranger) == set()
    with as_probe(replace(context_of(office.coordinator), active_grant_id=None)):
        assert EligibilityEvaluation.objects.count() == 0
    add_conflict(app, office.coordinator)
    assert _readable(office.coordinator) == set()
    for user in (office.coordinator, office.approver, office.graduate.user):
        with as_probe(context_of(user)):
            assert ApplicationFactSnapshot.objects.count() == 0


def test_ranks_are_left_out_for_anyone_with_a_conflict_in_the_cycle(office: Office) -> None:
    hidden, *others = [office.submitted(new_graduate()) for _ in range(3)]
    free, tied = _coordinator(), _coordinator()
    add_conflict(hidden, tied)
    whole = _shortlist(free, office.cycle)
    # The same score and facts, so the one sent first comes first.
    assert [(row.evaluation.application_id, row.rank) for row in whole.items] == [
        (hidden.pk, 1),
        (others[0].pk, 2),
        (others[1].pk, 3),
    ]
    partly = _shortlist(tied, office.cycle)
    assert not partly.ranks_shown
    assert [(row.evaluation.application_id, row.rank) for row in partly.items] == [
        (others[0].pk, None),
        (others[1].pk, None),
    ]
    shown = sign_in(tied).get(f"/api/v1/scholarship-cycles/{office.cycle.pk}/shortlist")
    assert str(hidden.pk) not in shown.content.decode()
    assert hidden.reference_code not in shown.content.decode()


def test_ranks_are_left_out_while_a_score_is_closed_to_the_reader(office: Office) -> None:
    office.under_review(new_graduate())
    office.submitted(new_graduate())
    second = _staff_later(office.reviewer)
    partly = _shortlist(second, office.cycle)
    assert (partly.ranks_shown, len(partly.items), partly.awaiting_my_review) == (False, 1, 1)
    assert partly.items[0].rank is None


# --- Trying rules out -----------------------------------------------------------------------------


def _numbers(found: cohorts.Preview) -> list[int]:
    cells = [found.people]
    for band in found.bands:
        cells += [band.people, *band.outcomes.values(), *band.scores]
    return [cell for cell in cells if cell is not None]


def test_a_preview_never_tells_about_fewer_than_five_people(office: Office) -> None:
    applied = [office.submitted(new_graduate()) for _ in range(6)]
    set_status(applied[0].beneficiary_id, "Inactive")
    found = cohorts.preview_rules(office.coordinator, office.cycle.pk, RULES, now=timezone.now())
    assert found.cohort == cohorts.Cohort.APPLICANTS
    county = next(band for band in found.bands if band.band == cohorts.SchoolBand.COUNTY)
    # Telling that five of six are eligible would tell that one is not.
    assert found.people == 6
    assert county.outcomes[GateOutcome.INELIGIBLE] is None
    assert county.outcomes[GateOutcome.ELIGIBLE] is None
    assert all(number == 0 or number >= cohorts.SMALLEST_GROUP for number in _numbers(found))
    path = f"scholarship-cycles/{office.cycle.pk}/rubric-preview"
    answer = send(sign_in(office.coordinator), "POST", path, {"gates": GATES, "parameters": PARAMETERS})
    assert answer.status_code == 200, answer.content
    text = answer.content.decode()
    assert not any(str(value) in text for app in applied for value in (app.pk, app.beneficiary_id))


def test_a_preview_needs_someone_with_no_tie_to_an_applicant(office: Office) -> None:
    add_conflict(office.submitted(), office.coordinator)
    now = timezone.now()
    assert _code(lambda: cohorts.preview_rules(office.coordinator, office.cycle.pk, RULES, now=now)) == (
        "cycle_conflict_of_interest"
    )
    applicant_and_staff = link_graduate(person(), office.graduate.id)
    assert _code(lambda: cohorts.preview_rules(applicant_and_staff, office.cycle.pk, RULES, now=now)) == (
        "permission_denied"
    )


def test_whoever_owes_a_recommendation_does_not_try_rules_out(office: Office) -> None:
    app = office.under_review()
    second = _staff_later(office.reviewer)

    def preview() -> object:
        return cohorts.preview_rules(second, office.cycle.pk, RULES, now=timezone.now())

    assert _code(preview) == "invalid_state_transition"
    assert _code(lambda: amend(office, second)) == "invalid_state_transition"
    office.review(app, second)
    assert preview()


# --- Amendments -----------------------------------------------------------------------------------


def test_an_approved_amendment_judges_everyone_again_beside_the_old_results(office: Office) -> None:
    apps = [office.submitted(new_graduate()) for _ in range(2)]
    proposer, approver = _coordinator(), _coordinator()
    row = amend(office, proposer)
    assert _code(lambda: approve_change(office, proposer, row)) == "second_person_required"
    assert approve_change(office, approver, row).state == "approved"
    with rls_transaction(SYSTEM_CONTEXT):
        cycle = ScholarshipCycle.objects.get(pk=office.cycle.pk)
        versions = list(RubricVersion.objects.filter(cycle=cycle).order_by("version_number"))
    assert [version.status for version in versions] == ["superseded", "frozen"]
    assert cycle.active_rubric_version_id == versions[1].pk
    for app in apps:
        first, second = evaluations_of(app)
        assert (first.rubric_version_id, first.gate_outcome) == (versions[0].pk, "ELIGIBLE")
        assert (second.rubric_version_id, second.gate_outcome) == (versions[1].pk, "INELIGIBLE")
        assert second.submitted_at == first.submitted_at
        assert second.fact_snapshot.inputs_commitment_sha256 != first.fact_snapshot.inputs_commitment_sha256
    assert {row.evaluation.gate_outcome for row in _shortlist(approver, cycle).items} == {"INELIGIBLE"}
    again = replace(office, cycle=cycle)
    assert _code(lambda: approve_change(again, approver, _fresh(row))) == "invalid_state_transition"


def _fresh(row: RubricAmendmentRequest) -> RubricAmendmentRequest:
    with rls_transaction(SYSTEM_CONTEXT):
        return RubricAmendmentRequest.objects.get(pk=row.pk)


def test_an_amendment_is_closed_to_anyone_with_a_conflict(office: Office) -> None:
    app = office.submitted()
    proposer, tied = _coordinator(), _coordinator()
    row = amend(office, proposer)
    with as_probe(context_of(tied)):
        assert RubricAmendmentRequest.objects.count() == 1
    add_conflict(app, tied)
    with as_probe(context_of(tied)):
        assert RubricAmendmentRequest.objects.count() == 0
    found = amendments.list_amendments(tied, office.cycle.pk, now=timezone.now())
    assert (found.items, found.has_conflict) == ([], True)
    assert _code(lambda: approve_change(office, tied, row)) == "cycle_conflict_of_interest"
    assert _code(lambda: amend(office, tied)) == "cycle_conflict_of_interest"


def test_an_amendment_written_against_replaced_rules_lapses(office: Office) -> None:
    proposer, approver = _coordinator(), _coordinator()
    late, first = amend(office, proposer), amend(office, proposer)
    approve_change(office, approver, first)
    assert _code(lambda: approve_change(office, approver, late)) == "conflict"


def test_the_expected_effect_leaves_out_small_groups(office: Office) -> None:
    for _ in range(3):
        office.submitted(new_graduate())
    row = amend(office, _coordinator())
    assert set(row.impact_summary_json.values()) <= {None, 0}


# --- The applicant --------------------------------------------------------------------------------


def _summary(graduate: Graduate, app: ScholarshipApplication) -> dict[str, Any]:
    answer = sign_in(graduate.user).get(f"/api/v1/portal/scholarship-applications/{app.pk}/eligibility-summary")
    assert answer.status_code == 200, answer.content
    found: dict[str, Any] = answer.json()
    return found


def _ineligible(office: Office) -> tuple[Graduate, ScholarshipApplication]:
    graduate = new_graduate()
    set_status(graduate.id, "Inactive")
    return graduate, office.submitted(graduate)


def _contest(graduate: Graduate, app: ScholarshipApplication) -> EligibilityContestRequest:
    evaluation = evaluations_of(app)[-1]
    return contests.submit_contest(
        graduate.user,
        app.pk,
        evaluation_id=evaluation.pk,
        reasons=["RECORD_STATUS"],
        statement="My record is out of date",
        now=timezone.now(),
    )


def _answer(
    user: AppUser, row: EligibilityContestRequest, outcome: ContestState = ContestState.UPHELD
) -> EligibilityContestRequest:
    return contests.answer_contest(
        user, row.pk, outcome, note="We checked the record", expected=match(1), now=timezone.now()
    )


def test_an_applicant_learns_kinds_of_facts_and_nothing_to_aim_at(office: Office) -> None:
    graduate, app = _ineligible(office)
    found = _summary(graduate, app)
    assert (found["outcome"], found["reasons"], found["can_contest"]) == ("INELIGIBLE", ["RECORD_STATUS"], True)
    assert found["criteria"] == [{"category": "DOCUMENTS", "weight_bps": 10000}]
    text = json.dumps(found)
    assert not any(word in text for word in ("score", "rank", "points", "beneficiary.status", "Active", "band"))
    path = f"/api/v1/portal/scholarship-applications/{app.pk}/eligibility-summary"
    # Not even staff who may preview the portal, since they could be reviewing the case.
    assert sign_in(office.coordinator).get(path).status_code == 404
    assert sign_in(new_graduate().user).get(path).status_code == 404


def _open_question(user: AppUser, app: ScholarshipApplication) -> str:
    answer = sign_in(user).get(f"/api/v1/scholarship-applications/{app.pk}")
    assert answer.status_code == 200, answer.content
    return str(answer.json()["open_question"])


def test_staff_are_told_when_nobody_can_settle_an_open_question(office: Office) -> None:
    admin = person(Role.SYSTEM_ADMIN)
    graduate, app = _ineligible(office)
    office.assign(app)
    office.review(app)
    office.decide(app, DecisionOutcome.DECLINED)
    row = _contest(graduate, app)
    applications.reconsider_application(
        office.approver,
        app.pk,
        reason=REASON,
        award_action=ReconsiderationAwardAction.HOLD,
        expected=match(fresh(app).version),
        now=timezone.now(),
    )
    assert _open_question(office.coordinator, app) == _open_question(office.approver, app) == "waiting"
    attest(admin, graduate.id)
    assert _open_question(office.approver, app) == "nobody_can_settle"
    # They have to recommend again, and an open question says something about the result.
    assert _open_question(office.reviewer, app) == "none"
    office.review(app)
    with pytest.raises(DomainError, match="nobody can settle it") as refused:
        office.decide(app)
    assert not any(word in str(refused.value).lower() for word in ("applicant", "result", "score", "eligible"))
    disabled, conflicted, newcomer = (person(Role.SCHOLARSHIP_APPROVER) for _ in range(3))
    with rls_transaction(SYSTEM_CONTEXT):
        AppUser.objects.filter(pk=disabled.pk).update(is_active=False)
        RoleGrant.objects.filter(user=newcomer).update(valid_until=timezone.now())
    add_conflict(app, conflicted)
    assert _open_question(office.approver, app) == "nobody_can_settle"
    _answer(person(Role.SCHOLARSHIP_APPROVER), row)
    assert _open_question(office.approver, app) == "none"


def test_an_open_request_is_answered_before_a_decision(office: Office) -> None:
    graduate, app = _ineligible(office)
    office.assign(app)
    office.review(app)
    row = _contest(graduate, app)
    with pytest.raises(InvalidTransitionError, match="open question that must be settled first"):
        office.decide(app, DecisionOutcome.DECLINED)
    decision = ScholarshipDecision(
        application=app,
        revision_number=1,
        outcome="DECLINED",
        decided_by=office.approver,
        supporting_review=latest_review(app),
        decided_at=timezone.now(),
        date_precision="EXACT_TIMESTAMP",
        source="PORTAL",
        reason=seal(app, REASON),
    )
    with (
        pytest.raises(DatabaseError, match="answered before a decision"),
        transaction.atomic(),
        as_probe(context_of(office.approver).as_system()),
    ):
        decision.save(force_insert=True)
    set_status(graduate.id, "Active")
    _answer(person(Role.SCHOLARSHIP_APPROVER), row, ContestState.REASSESSED)
    assert evaluations_of(app)[-1].gate_outcome == "ELIGIBLE"
    office.decide(app)
    assert fresh(app).state == "APPROVED"


def test_a_request_made_after_a_decision_can_still_change_the_result(office: Office) -> None:
    graduate, app = _ineligible(office)
    office.assign(app)
    office.review(app)
    office.decide(app, DecisionOutcome.DECLINED)
    row, answerer = _contest(graduate, app), person(Role.SCHOLARSHIP_APPROVER)
    set_status(graduate.id, "Active")
    assert _code(lambda: _answer(answerer, row, ContestState.REASSESSED)) == "invalid_state_transition"
    applications.reconsider_application(
        answerer,
        app.pk,
        reason=REASON,
        award_action=ReconsiderationAwardAction.HOLD,
        expected=match(fresh(app).version),
        now=timezone.now(),
    )
    _answer(answerer, row, ContestState.REASSESSED)
    assert evaluations_of(app)[-1].gate_outcome == "ELIGIBLE"


def test_a_request_is_judged_again_while_the_case_waits_for_information(office: Office) -> None:
    graduate, app = _ineligible(office)
    row = _contest(graduate, app)
    applications.transition_application(
        office.coordinator,
        app.pk,
        ApplicationCommand.REQUEST_INFORMATION,
        as_graduate=False,
        reason=REASON,
        expected=match(fresh(app).version),
        now=timezone.now(),
    )
    set_status(graduate.id, "Active")
    _answer(person(Role.SCHOLARSHIP_APPROVER), row, ContestState.REASSESSED)
    assert evaluations_of(app)[-1].gate_outcome == "ELIGIBLE"


def test_whoever_put_something_on_record_about_the_applicant_does_not_answer_them(office: Office) -> None:
    office = replace(office, cycle=open_cycle(office.coordinator, checklist=["fees"]))
    graduate, app = _ineligible(office)
    row = _contest(graduate, app)
    attested, revised, verified = (person(Role.SYSTEM_ADMIN) for _ in range(3))
    attest(attested, graduate.id, "none")

    def change(user: AppUser, changes: dict[str, Any], **more: Any) -> None:
        applications.revise_application(
            user,
            app.pk,
            changes,
            as_graduate=False,
            summary=REASON,
            expected=match(fresh(app).version),
            now=timezone.now(),
            **more,
        )

    change(revised, {"course_label": "BSc Law"})
    change(verified, {}, checklist=[applications.ChecklistChange("fees", ChecklistStatus.VERIFIED, "File 12")])
    for user in (attested, revised, verified):
        found = contests.list_contests(user, state=None, cursor=None, limit=10, now=timezone.now())
        assert found.items == []
        assert _code(lambda user=user: _answer(user, row)) == "not_found"  # type: ignore[misc]
    assert _answer(person(Role.SYSTEM_ADMIN), row).state == "upheld"


def test_whoever_entered_an_application_does_not_answer_the_applicant(office: Office) -> None:
    graduate, entered_by = new_graduate(), person(Role.SYSTEM_ADMIN)
    set_status(graduate.id, "Inactive")
    app = applications.create_application(
        entered_by,
        as_graduate=False,
        cycle_id=office.cycle.pk,
        graduate_id=graduate.id,
        course_label="BSc Law",
        now=timezone.now(),
    )
    applications.transition_application(
        graduate.user,
        app.pk,
        ApplicationCommand.SUBMIT,
        as_graduate=True,
        expected=match(app.version),
        now=timezone.now(),
    )
    row = _contest(graduate, app)
    assert _code(lambda: _answer(entered_by, row)) == "not_found"
    assert _answer(person(Role.SYSTEM_ADMIN), row).state == "upheld"


def test_access_as_the_applicant_opens_no_result_without_the_linked_account(office: Office) -> None:
    graduate, app = _ineligible(office)
    [result] = evaluations_of(app)
    now = timezone.now()
    assert contests.eligibility_summary(graduate.user, app.pk, now=now).can_contest
    with rls_transaction(SYSTEM_CONTEXT):
        Beneficiary.objects.filter(pk=graduate.id).update(user=None)
    for left_out in (graduate.user, link_graduate(person(), graduate.id)):
        assert _code(lambda who=left_out: contests.eligibility_summary(who, app.pk, now=now)) == "not_found"  # type: ignore[misc]
        assert _code(lambda who=left_out: _contest(replace(graduate, user=who), app)) == "not_found"  # type: ignore[misc]
        with (
            pytest.raises(DatabaseError, match="their own application"),
            transaction.atomic(),
            as_probe(context_of(left_out).as_system()),
        ):
            EligibilityContestRequest.objects.create(
                application=app,
                evaluation=result,
                submitted_by=left_out,
                sealed_reasons=seal(app, "x"),
                sealed_applicant_statement=seal(app, "x"),
                submitted_at=now,
                due_on=date(2099, 1, 1),
            )


def test_a_fact_attested_on_the_record_kept_counts_as_a_part_in_the_case(office: Office) -> None:
    graduate, app = _ineligible(office)
    row, kept, attested = _contest(graduate, app), new_graduate(), person(Role.SYSTEM_ADMIN)
    merge(graduate, kept)
    attest(attested, kept.id, "none")
    assert _code(lambda: _answer(attested, row)) == "not_found"
    answered = EligibilityContestRequest.objects.filter(pk=row.pk)
    with (
        pytest.raises(DatabaseError, match="no earlier part"),
        transaction.atomic(),
        as_probe(context_of(attested).as_system()),
    ):
        answered.update(
            state="upheld",
            version=2,
            adjudicated_by=attested,
            adjudicated_at=timezone.now(),
            sealed_resolution_note=row.sealed_applicant_statement,
        )
    assert _answer(person(Role.SYSTEM_ADMIN), row).state == "upheld"


def test_a_person_with_no_earlier_part_answers_a_request(office: Office) -> None:
    graduate, app = _ineligible(office)
    office.assign(app)
    office.review(app)
    office.decide(app)
    row = _contest(graduate, app)
    assert row.due_on == timezone.localdate(row.submitted_at) + timedelta(days=30)
    assert row.sealed_applicant_statement.startswith("gAAAA")
    assert _code(lambda: _contest(graduate, app)) == "duplicate_contest"
    assert _code(lambda: _answer(office.approver, row)) == "not_found"
    fresh_eyes = person(Role.SCHOLARSHIP_APPROVER)
    [listed] = contests.list_contests(fresh_eyes, state=None, cursor=None, limit=10, now=timezone.now()).items
    assert listed.contest.sealed_applicant_statement == "My record is out of date"
    _answer(fresh_eyes, row)
    assert _summary(graduate, app)["contest"]["resolution_note"] == "We checked the record"
    assert _summary(graduate, app)["can_contest"] is False


def test_a_request_about_a_result_is_closed_to_whoever_still_has_to_recommend(office: Office) -> None:
    graduate, app = _ineligible(office)
    office.assign(app)
    row = _contest(graduate, app)
    asked = _staff_later(office.reviewer, Role.SCHOLARSHIP_APPROVER)

    def listed() -> list[uuid.UUID]:
        page = contests.list_contests(asked, state=None, cursor=None, limit=10, now=timezone.now())
        return [item.contest.pk for item in page.items]

    assert listed() == []
    with as_probe(context_of(asked)):
        assert not EligibilityContestRequest.objects.exists()
    assert _code(lambda: _answer(asked, row)) == "not_found"


def test_a_request_can_end_in_a_new_result(office: Office) -> None:
    graduate, app = _ineligible(office)
    row = _contest(graduate, app)
    set_status(graduate.id, "Active")
    _answer(person(Role.SCHOLARSHIP_APPROVER), row, ContestState.REASSESSED)
    assert [made.gate_outcome for made in evaluations_of(app)] == ["INELIGIBLE", "ELIGIBLE"]
    assert _summary(graduate, app)["can_contest"] is False
    eligible = office.submitted()
    assert _code(lambda: _contest(office.graduate, eligible)) == "invalid_state_transition"


def test_destroying_a_persons_key_leaves_nothing_to_read(office: Office) -> None:
    graduate, app = _ineligible(office)
    office.submitted()
    _contest(graduate, app)
    with rls_transaction(SYSTEM_CONTEXT):
        assert destroy_subject_key("beneficiary", graduate.id, now=timezone.now())
    [listed] = contests.list_contests(
        person(Role.SCHOLARSHIP_APPROVER), state=None, cursor=None, limit=10, now=timezone.now()
    ).items
    assert listed.contest.sealed_applicant_statement == ERASED_TEXT
    approve_change(office, _coordinator(), amend(office, _coordinator()))
    # Their facts are gone, so no later rules can judge them; the first result stays.
    assert [made.evaluation_sequence for made in evaluations_of(app)] == [1]


# --- Attested facts -------------------------------------------------------------------------------


def test_an_attested_fact_judges_open_applications_again(office: Office) -> None:
    office = replace(office, cycle=open_cycle(office.coordinator, NEED))
    app = office.submitted()
    assert [made.gate_outcome for made in evaluations_of(app)] == ["NEEDS_VERIFICATION"]
    row = attest(office.coordinator, office.graduate.id, evidence_note="Saw the fee statement")
    assert row.sealed_evidence_note.startswith("gAAAA")
    attest(office.coordinator, office.graduate.id, "none", effective_on=date(2026, 1, 6))
    assert [made.gate_outcome for made in evaluations_of(app)] == ["NEEDS_VERIFICATION", "ELIGIBLE", "INELIGIBLE"]


def test_nobody_attests_about_themselves_or_outside_the_list(office: Office) -> None:
    insider = link_graduate(person(), office.graduate.id)
    app = office.submitted()
    _refused(
        lambda: BeneficiaryFactAttestation.objects.create(
            beneficiary_id=app.beneficiary_id,
            fact_key="attestation.fee_need_band",
            coded_value_json="full",
            effective_on=date(2026, 1, 5),
            attested_by=insider,
        ),
        "names the person who made it",
    )
    for key, value in (("beneficiary.status", "Active"), ("attestation.welfare", True)):
        assert _code(lambda k=key, v=value: attest(office.coordinator, office.graduate.id, v, fact_key=k)) in {  # type: ignore[misc]
            "validation_failed",
            "unknown_fact",
        }
    with connection.cursor() as cursor:
        for key, coded in (
            ("attestation.fee_need_band", '"a lot, their father left"'),
            ("beneficiary.status", '"Active"'),
            ("attestation.community_service_hours", "5001"),
        ):
            cursor.execute("SELECT scholarships_attested_value_fits(%s, %s::jsonb)", [key, coded])
            assert cursor.fetchone() == (False,)
        cursor.execute("SELECT scholarships_is_linked(%s, %s)", [app.beneficiary_id, insider.pk])
        assert cursor.fetchone() == (True,)
        cursor.execute("SELECT scholarships_is_linked(%s, %s)", [uuid.uuid4(), insider.pk])
        assert cursor.fetchone() == (True,)


@pytest.mark.parametrize("about", ["this application", "an earlier one"])
def test_whoever_stepped_away_from_an_applicant_attests_nothing_about_them(office: Office, about: str) -> None:
    earlier = office.submitted()
    office = replace(office, cycle=open_cycle(office.coordinator, NEED))
    app = office.submitted()
    relative = _coordinator()
    mine = attest(relative, office.graduate.id, "partial")
    add_conflict(app if about == "this application" else earlier, relative)
    before = len(evaluations_of(app))
    assert _code(lambda: attest(relative, office.graduate.id)) == "permission_denied"
    _refused_past_the_service(relative, office.graduate.id)
    assert len(evaluations_of(app)) == before
    assert _code(lambda: replays.attestation_again(relative, mine.pk, now=timezone.now())) == "not_found"
    with as_probe(context_of(relative)):
        assert not BeneficiaryFactAttestation.objects.exists()
    with as_probe(context_of(office.coordinator)):
        assert BeneficiaryFactAttestation.objects.count() == 1


def _refused_past_the_service(relative: AppUser, about: uuid.UUID) -> None:
    row = BeneficiaryFactAttestation(
        beneficiary_id=about,
        fact_key="attestation.fee_need_band",
        coded_value_json="full",
        effective_on=date(2026, 1, 5),
        attested_by=relative,
    )
    with (
        pytest.raises(DatabaseError, match="conflict of interest"),
        transaction.atomic(),
        as_probe(context_of(relative).as_system()),
    ):
        row.save(force_insert=True)


def test_a_conflict_follows_the_applicant_to_the_record_kept(office: Office) -> None:
    app, relative, kept = office.submitted(), _coordinator(), new_graduate()
    add_conflict(app, relative)
    merge(office.graduate, kept)
    assert _code(lambda: attest(relative, kept.id)) == "permission_denied"
    _refused_past_the_service(relative, kept.id)
    assert attest(office.coordinator, kept.id)


def test_the_database_fills_in_who_sees_scores() -> None:
    column = "SELECT column_default FROM information_schema.columns WHERE table_name = %s AND column_name = %s"
    with connection.cursor() as cursor:
        cursor.execute(column, ["scholarships_scholarshipcycle", "score_visibility_policy"])
        [default] = cursor.fetchone()
    assert "blind_until_recommendation_submitted" in default


def _facts_of(beneficiary_id: uuid.UUID) -> Facts:
    subject = FactSubject(beneficiary_id)
    return resolve_facts([subject])[subject]


def _answered(world: World, content: Definition, answers: Mapping[str, object], minutes: int = 1) -> uuid.UUID:
    campaign = world.opened(content)
    world.send(campaign, answers, now=world.now + timedelta(minutes=minutes))
    with rls_transaction(SYSTEM_CONTEXT):
        return SurveySubmission.objects.get(campaign=campaign).pk


SUPPORT = choice("fee_support", "none", "partial", "full", eligibility_safe=True, required=False)


def _vouch(office: Office, graduate_id: uuid.UUID, value: str, submission: uuid.UUID | None) -> object:
    return attest(
        office.coordinator, graduate_id, value, fact_key="survey.fee_support", survey_submission_id=submission
    )


def test_what_someone_said_in_a_survey_counts_once_it_is_vouched_for(office: Office) -> None:
    world: World = new_world()
    unmarked = choice("study_mode", "full_time", "part_time")
    answers: dict[str, object] = {"fee_support": "full", "study_mode": "full_time"}
    submission = _answered(world, definition(SUPPORT, unmarked), answers)
    [(_, beneficiary)] = world.graduates
    assert "survey.fee_support" not in _facts_of(beneficiary.pk)
    assert _code(lambda: _vouch(office, beneficiary.pk, "none", submission)) == "validation_failed"
    assert _code(lambda: _vouch(office, beneficiary.pk, "full", None)) == "validation_failed"
    study_mode = {"fact_key": "survey.study_mode", "survey_submission_id": submission}
    assert _code(lambda: attest(office.coordinator, beneficiary.pk, "full_time", **study_mode)) == "validation_failed"
    _vouch(office, beneficiary.pk, "full", submission)
    assert _facts_of(beneficiary.pk)["survey.fee_support"] == Fact("full", is_verified=False)
    row = BeneficiaryFactAttestation(
        beneficiary=beneficiary,
        fact_key="survey.fee_support",
        coded_value_json="none",
        effective_on=date(2026, 1, 5),
        attested_by=office.coordinator,
    )
    with (
        pytest.raises(DatabaseError, match="attested as they said it"),
        transaction.atomic(),
        as_probe(context_of(office.coordinator).as_system()),
    ):
        row.save(force_insert=True)


def test_the_database_compares_an_attestation_with_the_same_persons_answers(office: Office) -> None:
    world: World = new_world()
    submission = _answered(world, definition(SUPPORT), {"fee_support": "full"})
    [(_, beneficiary)] = world.graduates
    stranger = record(new_graduate())

    def write(about: Beneficiary, value: str) -> uuid.UUID:
        with transaction.atomic(), as_probe(context_of(office.coordinator).as_system()):
            row = BeneficiaryFactAttestation.objects.create(
                beneficiary=about,
                fact_key="survey.fee_support",
                coded_value_json=value,
                sealed_value=seal_text(about.pk, "1"),
                effective_on=date(2026, 1, 5),
                attested_by=office.coordinator,
                source_survey_submission_id=submission,
                source_answers_sha256="0" * 64,
                sealed_answers_nonce=seal_text(about.pk, "1"),
            )
            return row.pk

    with pytest.raises(DatabaseError, match="attested as they said it"):
        write(beneficiary, "none")
    with pytest.raises(DatabaseError, match="the same person's answers"):
        write(stranger, "full")
    kept = write(beneficiary, "full")
    with rls_transaction(SYSTEM_CONTEXT):
        assert BeneficiaryFactAttestation.objects.get(pk=kept).coded_value_json is None


def test_the_database_keeps_no_attested_value_it_can_read(office: Office) -> None:
    def write(**fields: Any) -> None:
        with transaction.atomic(), as_probe(context_of(office.coordinator).as_system()):
            BeneficiaryFactAttestation.objects.create(
                beneficiary_id=office.graduate.id,
                fact_key="attestation.fee_need_band",
                effective_on=date(2026, 1, 5),
                attested_by=office.coordinator,
                **fields,
            )

    sealed = seal_text(office.graduate.id, "1")
    for value in ("a lot", None):
        with pytest.raises(DatabaseError, match="a value the list allows"):
            write(coded_value_json=value, sealed_value=sealed)
    for readable in ("", "full"):
        with pytest.raises(IntegrityError, match="attestation_text_sealed"):
            write(coded_value_json="full", sealed_value=readable)


def test_the_database_refuses_rules_that_share_out_the_weight_of_a_blank_answer(office: Office) -> None:
    cycle = new_cycle(office.coordinator)
    draft_rules(cycle, by=office.coordinator)
    blank = {
        "param_id": "support",
        "label": "Fee support",
        "fact": "survey.fee_support",
        "weight_bps": 10_000,
        "missing_policy": "PROPORTIONAL_RENORMALIZE",
        "scorer": {"kind": "enum_points", "points": {"none": 10_000}, "otherwise_bps": 0},
    }

    def write(policy: str) -> None:
        with transaction.atomic(), as_probe(context_of(office.coordinator).as_system()):
            RubricVersion.objects.filter(cycle=cycle).update(
                parameters_json=[{**blank, "missing_policy": policy}], version=F("version") + 1
            )

    with pytest.raises(DatabaseError, match="rules use listed facts"):
        write("PROPORTIONAL_RENORMALIZE")
    write("REQUIRE_VERIFICATION")


def test_a_later_survey_changes_nothing_by_itself(office: Office) -> None:
    world: World = new_world()
    first = _answered(world, definition(SUPPORT), {"fee_support": "full"})
    [(_, beneficiary)] = world.graduates
    _vouch(office, beneficiary.pk, "full", first)
    for minutes, answers in enumerate(({"fee_support": "none"}, {}), start=2):
        _answered(world, definition(SUPPORT), answers, minutes)
        assert _facts_of(beneficiary.pk)["survey.fee_support"].value == "full"


def test_the_digest_of_survey_answers_cannot_be_matched_to_a_guess(office: Office) -> None:
    world: World = new_world()
    answers: dict[str, object] = {"fee_support": "full"}
    submission = _answered(world, definition(SUPPORT), answers)
    [(_, beneficiary)] = world.graduates
    rows = [_vouch(office, beneficiary.pk, "full", submission) for _ in range(2)]
    first, second = (cast(BeneficiaryFactAttestation, row) for row in rows)
    assert first.source_answers_sha256 != second.source_answers_sha256
    assert hashlib.sha256(canonical(answers)).hexdigest() != first.source_answers_sha256
    [nonce] = _opened(first)
    assert nonce is not None
    assert salted_digest(bytes.fromhex(nonce), answers) == first.source_answers_sha256
    with rls_transaction(SYSTEM_CONTEXT):
        assert destroy_subject_key("beneficiary", beneficiary.pk, now=timezone.now())
    assert _opened(first) == [None]


def _opened(row: BeneficiaryFactAttestation) -> list[str | None]:
    with rls_transaction(SYSTEM_CONTEXT):
        return SubjectTextSealer().unseal_each("beneficiary", [(row.beneficiary_id, row.sealed_answers_nonce)])


def test_the_rules_ask_the_shared_question_about_who_is_under_eighteen(office: Office) -> None:
    grown = office.graduate.id
    with rls_transaction(SYSTEM_CONTEXT):
        Beneficiary.objects.filter(pk=grown).update(date_of_birth=date(1990, 1, 1), birth_year=1990)
    assert _facts_of(grown)["beneficiary.is_minor"] == Fact(True, is_verified=False)
    with rls_transaction(SYSTEM_CONTEXT):
        now, by = timezone.now(), office.coordinator
        Beneficiary.objects.filter(pk=grown).update(
            stage="Graduate", dob_verified_at=now, dob_verified_by=by, attained_majority_at=now
        )
        MajorityTransitionCase.objects.update_or_create(
            beneficiary_id=grown,
            defaults={
                "status": "completed",
                "verified_at": now,
                "verified_by": by,
                "completed_at": now,
                "adult_user": office.graduate.user,
            },
        )
    assert _facts_of(grown)["beneficiary.is_minor"] == Fact(False)


# --- Awards ---------------------------------------------------------------------------------------


def _holds(graduate_id: uuid.UUID) -> list[LegalHold]:
    with rls_transaction(SYSTEM_CONTEXT):
        return list(LegalHold.objects.filter(subject_id=graduate_id).order_by("placed_at"))


def _move(office: Office, award: ScholarshipAward, command: AwardCommand) -> ScholarshipAward:
    return awards.transition_award(
        office.coordinator, award.pk, command, reason=REASON, expected=match(award.version), now=timezone.now()
    )


def test_an_award_that_starts_keeps_its_records_for_seven_years(office: Office) -> None:
    award = office.award(office.approved())
    assert _holds(office.graduate.id) == []
    award = _move(office, award, AwardCommand.ACTIVATE)
    [hold] = _holds(office.graduate.id)
    assert award.ends_on is not None
    assert hold.hold_origin == "statutory_award"
    assert hold.retain_until is not None
    assert timezone.localdate(hold.retain_until) == date(award.ends_on.year + 8, 1, 1)
    assert str(award.pk) not in hold.hold_scope_key
    award = awards.update_award(
        office.coordinator,
        award.pk,
        {"ends_on": award.ends_on + timedelta(days=400)},
        expected=match(award.version),
        now=timezone.now(),
    )
    assert len(_holds(office.graduate.id)) == 2


def test_a_refused_activation_places_no_hold(office: Office) -> None:
    award = office.award(office.approved())
    assert _code(lambda: _move(office, award, AwardCommand.RESUME)) == "invalid_state_transition"
    with pytest.raises(DomainError):
        awards.transition_award(
            office.approver,
            award.pk,
            AwardCommand.ACTIVATE,
            reason=REASON,
            expected=match(award.version),
            now=timezone.now(),
        )
    assert _holds(office.graduate.id) == []

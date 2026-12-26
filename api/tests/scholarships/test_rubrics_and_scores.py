"""Rules written by one person and put in force by another, and who reads what they lead to."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from dataclasses import replace
from datetime import date, timedelta
from typing import Any

import pytest
from django.db import connection, transaction
from django.db.models import F
from django.db.utils import DatabaseError
from django.utils import timezone

from apps.identity.domain.roles import Role
from apps.identity.models import AppUser
from apps.platform.domain.errors import DomainError
from apps.platform.services.paging import Page
from apps.platform.services.personal_data import ERASED_TEXT
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.retention.models import LegalHold
from apps.retention.services.subject_keys import destroy_subject_key
from apps.scholarships.adapters.fact_sources import FactSubject, resolve_facts
from apps.scholarships.domain.enums import AwardCommand, ContestState, ScoreVisibility
from apps.scholarships.domain.facts import FactValue
from apps.scholarships.domain.rubric import GateOutcome
from apps.scholarships.models import (
    ApplicationFactSnapshot,
    BeneficiaryFactAttestation,
    EligibilityContestRequest,
    EligibilityEvaluation,
    RubricAmendmentRequest,
    RubricVersion,
    ScholarshipApplication,
    ScholarshipAward,
    ScholarshipCycle,
)
from apps.scholarships.services import (
    amendments,
    applications,
    attestations,
    awards,
    cohorts,
    contests,
    rubrics,
    shortlist,
)
from tests.conftest import as_probe, context_of, sign_in
from tests.scholarships.support import (
    ASSESSMENT,
    GATES,
    PARAMETERS,
    REASON,
    RULES,
    Graduate,
    Office,
    add_conflict,
    draft_rules,
    fresh,
    link_graduate,
    match,
    new_cycle,
    new_graduate,
    open_cycle,
    person,
    send,
    set_status,
)
from tests.surveys.support import World, choice, definition, new_world
from tests.workspaces.support import committee, member, seat

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("production_database", "probe_role", "decisions_open")]
EVERYTHING = Page(0, 100)
# Turns the usual result round: active records are no longer eligible.
STRICTER = rubrics.Rules({"op": "eq", "fact": "beneficiary.status", "value": "Inactive"}, list(PARAMETERS))


def _code(work: Callable[[], object]) -> str:
    with pytest.raises(DomainError) as refused:
        work()
    return refused.value.code


def _refused(work: Callable[[], object], words: str) -> None:
    with pytest.raises(DatabaseError, match=words), transaction.atomic(), rls_transaction(SYSTEM_CONTEXT):
        work()


def _evaluations(app: ScholarshipApplication) -> list[EligibilityEvaluation]:
    with rls_transaction(SYSTEM_CONTEXT):
        rows = EligibilityEvaluation.objects.filter(application=app).order_by("evaluation_sequence")
        return list(rows.select_related("rubric_version", "fact_snapshot"))


def _coordinator() -> AppUser:
    return person(Role.SCHOLARSHIP_COORDINATOR)


def _readable(user: AppUser) -> set[uuid.UUID]:
    """The applications whose scores the database itself gives this person, connected as the application is."""
    with as_probe(context_of(user)):
        return set(EligibilityEvaluation.objects.values_list("application_id", flat=True))


def _shortlist(user: AppUser, cycle: ScholarshipCycle) -> shortlist.Shortlist:
    return shortlist.list_shortlist(user, cycle.pk, EVERYTHING, now=timezone.now())


def _amend(office: Office, by: AppUser, written: rubrics.Rules = STRICTER) -> RubricAmendmentRequest:
    with rls_transaction(SYSTEM_CONTEXT):
        cycle = ScholarshipCycle.objects.get(pk=office.cycle.pk)
    return amendments.propose_amendment(
        by,
        cycle.pk,
        written,
        board_justification=REASON,
        dpia_reference_code=ASSESSMENT,
        expected=match(cycle.version),
        now=timezone.now(),
    )


def _approve(office: Office, by: AppUser, row: RubricAmendmentRequest) -> RubricAmendmentRequest:
    return amendments.approve_amendment(by, office.cycle.pk, row.pk, expected=match(row.version), now=timezone.now())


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
    assert _evaluations(office.apply(new_graduate())) == []
    app = office.submitted()
    [made] = _evaluations(app)
    assert (made.gate_outcome, made.total_score_bps, made.evaluation_sequence) == ("ELIGIBLE", 2000, 1)
    assert made.parameter_scores_json == [
        {
            "param_id": "documents",
            "points_bps": 2000,
            "weight_bps": 10000,
            "missing_policy_applied": None,
            "reason_code": "SCORED",
        }
    ]
    with connection.cursor() as cursor:
        cursor.execute("SELECT to_jsonb(s)::text FROM scholarships_applicationfactsnapshot s")
        stored = " ".join(row[0] for row in cursor.fetchall())
    assert made.fact_snapshot.sealed_inputs_token.startswith("gAAAA")
    assert not any(word in stored for word in ("Active", "beneficiary.", "documents", "hash_nonce"))


def test_kept_results_never_change_and_hold_codes_only(office: Office) -> None:
    app = office.submitted()
    [made] = _evaluations(app)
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
            "parameter_scores_json": made.parameter_scores_json,
            "submitted_at": made.submitted_at,
        }
        EligibilityEvaluation.objects.create(**{**values, **fields})

    _refused(lambda: snapshot('{"facts": {}}'), "snapshot_sealed")
    [score] = made.parameter_scores_json
    wrong: list[Any] = [[{**score, "note": "Lives alone"}], [{**score, "reason_code": "Lives alone"}], [], {}]
    for scores in wrong:
        _refused(lambda scores=scores: another(parameter_scores_json=scores), "codes and points only")  # type: ignore[misc]
    _refused(lambda: another(gate_reason_codes_json=["Asha is poor"]), "codes and points only")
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


def test_a_coordinator_asked_to_review_is_blind_too(office: Office) -> None:
    app = office.submitted()
    second = _coordinator()
    assert _readable(second) == {app.pk}
    office.assign(app, second)
    assert _readable(second) == set()
    office.review(app, second)
    assert _readable(second) == {app.pk}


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
    app, second = office.submitted(new_graduate()), _coordinator()
    office.submitted(new_graduate())
    office.assign(app, second)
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


# --- Amendments -----------------------------------------------------------------------------------


def test_an_approved_amendment_judges_everyone_again_beside_the_old_results(office: Office) -> None:
    apps = [office.submitted(new_graduate()) for _ in range(2)]
    proposer, approver = _coordinator(), _coordinator()
    row = _amend(office, proposer)
    assert _code(lambda: _approve(office, proposer, row)) == "second_person_required"
    assert _approve(office, approver, row).state == "approved"
    with rls_transaction(SYSTEM_CONTEXT):
        cycle = ScholarshipCycle.objects.get(pk=office.cycle.pk)
        versions = list(RubricVersion.objects.filter(cycle=cycle).order_by("version_number"))
    assert [version.status for version in versions] == ["superseded", "frozen"]
    assert cycle.active_rubric_version_id == versions[1].pk
    for app in apps:
        first, second = _evaluations(app)
        assert (first.rubric_version_id, first.gate_outcome) == (versions[0].pk, "ELIGIBLE")
        assert (second.rubric_version_id, second.gate_outcome) == (versions[1].pk, "INELIGIBLE")
        assert second.submitted_at == first.submitted_at
        assert second.fact_snapshot.inputs_commitment_sha256 != first.fact_snapshot.inputs_commitment_sha256
    assert {row.evaluation.gate_outcome for row in _shortlist(approver, cycle).items} == {"INELIGIBLE"}
    again = replace(office, cycle=cycle)
    assert _code(lambda: _approve(again, approver, _fresh(row))) == "invalid_state_transition"


def _fresh(row: RubricAmendmentRequest) -> RubricAmendmentRequest:
    with rls_transaction(SYSTEM_CONTEXT):
        return RubricAmendmentRequest.objects.get(pk=row.pk)


def test_an_amendment_is_closed_to_anyone_with_a_conflict(office: Office) -> None:
    app = office.submitted()
    proposer, tied = _coordinator(), _coordinator()
    row = _amend(office, proposer)
    with as_probe(context_of(tied)):
        assert RubricAmendmentRequest.objects.count() == 1
    add_conflict(app, tied)
    with as_probe(context_of(tied)):
        assert RubricAmendmentRequest.objects.count() == 0
    found = amendments.list_amendments(tied, office.cycle.pk, now=timezone.now())
    assert (found.items, found.has_conflict) == ([], True)
    assert _code(lambda: _approve(office, tied, row)) == "cycle_conflict_of_interest"
    assert _code(lambda: _amend(office, tied)) == "cycle_conflict_of_interest"


def test_an_amendment_written_against_replaced_rules_lapses(office: Office) -> None:
    proposer, approver = _coordinator(), _coordinator()
    late, first = _amend(office, proposer), _amend(office, proposer)
    _approve(office, approver, first)
    assert _code(lambda: _approve(office, approver, late)) == "conflict"


def test_the_expected_effect_leaves_out_small_groups(office: Office) -> None:
    for _ in range(3):
        office.submitted(new_graduate())
    row = _amend(office, _coordinator())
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
    evaluation = _evaluations(app)[-1]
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
    row = _contest(graduate, app)
    asked = person(Role.SCHOLARSHIP_APPROVER)

    def listed() -> list[uuid.UUID]:
        page = contests.list_contests(asked, state=None, cursor=None, limit=10, now=timezone.now())
        return [item.contest.pk for item in page.items]

    assert listed() == [row.pk]
    office.assign(app, asked)
    assert listed() == []
    with as_probe(context_of(asked)):
        assert not EligibilityContestRequest.objects.exists()
    assert _code(lambda: _answer(asked, row)) == "not_found"


def test_a_request_can_end_in_a_new_result(office: Office) -> None:
    graduate, app = _ineligible(office)
    row = _contest(graduate, app)
    set_status(graduate.id, "Active")
    _answer(person(Role.SCHOLARSHIP_APPROVER), row, ContestState.REASSESSED)
    assert [made.gate_outcome for made in _evaluations(app)] == ["INELIGIBLE", "ELIGIBLE"]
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
    _approve(office, _coordinator(), _amend(office, _coordinator()))
    # Their facts are gone, so no later rules can judge them; the first result stays.
    assert [made.evaluation_sequence for made in _evaluations(app)] == [1]


# --- Attested facts -------------------------------------------------------------------------------

NEED = rubrics.Rules({"op": "in", "fact": "attestation.fee_need_band", "values": ["partial", "full"]}, list(PARAMETERS))


def _attest(
    user: AppUser, graduate_id: uuid.UUID, value: FactValue = "full", **more: Any
) -> BeneficiaryFactAttestation:
    fields: dict[str, Any] = {"fact_key": "attestation.fee_need_band", "effective_on": date(2026, 1, 5), **more}
    return attestations.attest_fact(
        user,
        graduate_id,
        attestations.Attested(value=value, **fields),
        now=timezone.now(),
    )


def test_an_attested_fact_judges_open_applications_again(office: Office) -> None:
    office = replace(office, cycle=open_cycle(office.coordinator, NEED))
    app = office.submitted()
    assert [made.gate_outcome for made in _evaluations(app)] == ["NEEDS_VERIFICATION"]
    row = _attest(office.coordinator, office.graduate.id, evidence_note="Saw the fee statement")
    assert row.sealed_evidence_note.startswith("gAAAA")
    _attest(office.coordinator, office.graduate.id, "none", effective_on=date(2026, 1, 6))
    assert [made.gate_outcome for made in _evaluations(app)] == ["NEEDS_VERIFICATION", "ELIGIBLE", "INELIGIBLE"]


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
        assert _code(lambda k=key, v=value: _attest(office.coordinator, office.graduate.id, v, fact_key=k)) in {  # type: ignore[misc]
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


def test_only_answers_marked_safe_reach_the_rules(office: Office) -> None:
    world: World = new_world()
    marked = definition(
        choice("fee_support", "none", "partial", "full", eligibility_safe=True),
        choice("study_mode", "full_time", "part_time"),
    )
    campaign = world.opened(marked)
    world.send(campaign, {"fee_support": "full", "study_mode": "full_time"})
    [(_, beneficiary)] = world.graduates
    subject = FactSubject(beneficiary.pk)
    found = resolve_facts([subject], date(2026, 6, 1))[subject]
    assert (found["survey.fee_support"].value, found["survey.fee_support"].is_verified) == ("full", False)
    assert "survey.study_mode" not in found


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

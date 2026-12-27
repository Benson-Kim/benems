"""Builds scholarship cases the way people do: through the API and the services."""

from __future__ import annotations

import itertools
import json
import threading
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from typing import Any

from django.db import connection
from django.test import Client
from django.utils import timezone

from apps.beneficiaries.models import Beneficiary
from apps.beneficiaries.services import merges
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser
from apps.platform.http.etag import IfMatch
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.scholarships.domain.enums import (
    ApplicationCommand,
    DecisionOutcome,
    Recommendation,
    ScoreVisibility,
)
from apps.scholarships.domain.facts import FactValue
from apps.scholarships.domain.rules import AwardTerms
from apps.scholarships.models import (
    BeneficiaryFactAttestation,
    EligibilityEvaluation,
    ReviewAssignment,
    RubricAmendmentRequest,
    RubricVersion,
    ScholarshipApplication,
    ScholarshipAward,
    ScholarshipConflict,
    ScholarshipCycle,
    ScholarshipDecision,
    ScholarshipReview,
)
from apps.scholarships.services import amendments, applications, attestations, awards, cycles, decisions, reviews
from apps.scholarships.services.case_text import seal
from apps.scholarships.services.rubrics import Rules, draft_rubric
from apps.scholarships.services.rubrics import open_cycle as open_with_rules
from tests.conftest import context_of, grant
from tests.people import graduate_scope, new_beneficiary, new_school, staff

_serial = itertools.count(1)
REASON = "A reason worth recording"
ASSESSMENT = "DPIA/2026-01"
# Anyone with an active record is eligible, and verified documents earn the points.
GATES: Mapping[str, Any] = {"op": "eq", "fact": "beneficiary.status", "value": "Active"}
PARAMETERS: Sequence[Mapping[str, Any]] = (
    {
        "param_id": "documents",
        "label": "Documents verified",
        "fact": "documents.required_count_verified",
        "weight_bps": 10_000,
        "missing_policy": "REQUIRE_VERIFICATION",
        "scorer": {
            "kind": "band_table",
            "bands": [{"from": 0, "points_bps": 2_000}, {"from": 1, "points_bps": 10_000}],
        },
    },
)
RULES = Rules(GATES, list(PARAMETERS))
# Turns the usual result round: active records are no longer eligible.
STRICTER = Rules({"op": "eq", "fact": "beneficiary.status", "value": "Inactive"}, list(PARAMETERS))
# Nobody is eligible until staff attest what they need.
NEED = Rules({"op": "in", "fact": "attestation.fee_need_band", "values": ["partial", "full"]}, list(PARAMETERS))


def match(version: int) -> IfMatch:
    return IfMatch(frozenset({f'"{version}"'}))


def person(*roles: Role) -> AppUser:
    user = AppUser.objects.create_user(f"colleague{next(_serial)}@example.invalid", must_enroll_mfa=False)
    for role in roles:
        grant(user, role)
    return AppUser.objects.get(pk=user.pk)


def link_graduate(user: AppUser, graduate_id: uuid.UUID, **extra: Any) -> AppUser:
    """Give the person a graduate's access, and nothing more: no account is linked to the record by it."""
    grant(user, Role.GRADUATE, ScopeType.GRADUATE, scope_id=graduate_id, **extra)
    return AppUser.objects.get(pk=user.pk)


def own_record(user: AppUser, graduate_id: uuid.UUID) -> AppUser:
    """Make the record theirs: the account linked to it, in place of any other, and the access that opens it."""
    with rls_transaction(SYSTEM_CONTEXT):
        Beneficiary.objects.filter(user=user).update(user=None)
        Beneficiary.objects.filter(pk=graduate_id).update(user=user)
    return link_graduate(user, graduate_id)


@dataclass(frozen=True, slots=True)
class Graduate:
    id: uuid.UUID
    name: str
    user: AppUser


def new_graduate(name: str = "") -> Graduate:
    record = new_beneficiary(new_school(), name or f"Graduate {next(_serial)}")
    graduate_scope(record)
    return Graduate(record.pk, record.full_name, own_record(person(), record.pk))


@dataclass(slots=True)
class Office:
    """The people of a programme, one open cycle and one graduate."""

    coordinator: AppUser
    reviewer: AppUser
    approver: AppUser
    graduate: Graduate
    cycle: ScholarshipCycle

    def apply(self, graduate: Graduate | None = None, *, course: str = "BSc Nursing") -> ScholarshipApplication:
        applicant = graduate or self.graduate
        return applications.create_application(
            applicant.user,
            as_graduate=True,
            cycle_id=self.cycle.pk,
            graduate_id=applicant.id,
            course_label=course,
            now=timezone.now(),
        )

    def submitted(self, graduate: Graduate | None = None) -> ScholarshipApplication:
        app = self.apply(graduate)
        return applications.transition_application(
            (graduate or self.graduate).user,
            app.pk,
            ApplicationCommand.SUBMIT,
            as_graduate=True,
            expected=match(app.version),
            now=timezone.now(),
        )

    def assign(
        self, app: ScholarshipApplication, reviewer: AppUser | None = None, *, by: AppUser | None = None
    ) -> ReviewAssignment:
        app = fresh(app)
        assignment, _ = reviews.assign_reviewer(
            by or self.coordinator,
            app.pk,
            (reviewer or self.reviewer).pk,
            expected=match(app.version),
            now=timezone.now(),
        )
        return assignment

    def under_review(self, graduate: Graduate | None = None) -> ScholarshipApplication:
        app = self.submitted(graduate)
        self.assign(app)
        return fresh(app)

    def review(self, app: ScholarshipApplication, reviewer: AppUser | None = None) -> ScholarshipReview:
        app, author = fresh(app), reviewer or self.reviewer
        assignment = assignment_of(app, author)
        review, _, _ = reviews.submit_review(
            author,
            assignment.pk,
            recommendation=Recommendation.AWARD,
            rationale=REASON,
            case_revision=app.current_revision,
            application_version=app.version,
            expected=match(assignment.version),
            now=timezone.now(),
        )
        return review

    def ready(self, graduate: Graduate | None = None) -> ScholarshipApplication:
        app = self.under_review(graduate)
        self.review(app)
        return fresh(app)

    def decide(
        self, app: ScholarshipApplication, outcome: DecisionOutcome = DecisionOutcome.APPROVED
    ) -> ScholarshipDecision:
        """Needs the test to have opened decisions."""
        app = fresh(app)
        decision, _, _ = decisions.record_decision(
            self.approver,
            app.pk,
            outcome=outcome,
            reason=REASON,
            case_revision=app.current_revision,
            supporting_review_id=latest_review(app).pk,
            expected=match(app.version),
            now=timezone.now(),
        )
        return decision

    def approved(self, graduate: Graduate | None = None) -> ScholarshipApplication:
        app = self.ready(graduate)
        self.decide(app)
        return fresh(app)

    def award(self, app: ScholarshipApplication, terms: AwardTerms | None = None) -> ScholarshipAward:
        app = fresh(app)
        return awards.create_award(
            self.coordinator,
            app.pk,
            terms or full_terms(),
            reason=REASON,
            expected=match(app.version),
            now=timezone.now(),
        )


def scores_shown(office: Office) -> Office:
    """The same people with a cycle that shows scores to its reviewers, so approvers and coordinators may review."""
    return replace(
        office, cycle=open_cycle(office.coordinator, visibility=ScoreVisibility.VISIBLE_TO_ASSIGNED_REVIEWERS)
    )


def full_terms() -> AwardTerms:
    today = timezone.now().date()
    return AwardTerms(
        today - timedelta(days=30), today + timedelta(days=300), 5_000_000, "KES", "Keep a passing grade."
    )


def new_cycle(
    coordinator: AppUser,
    *,
    reviews_needed: int = 1,
    checklist: Sequence[str] = (),
    visibility: ScoreVisibility = ScoreVisibility.BLIND_UNTIL_RECOMMENDATION_SUBMITTED,
    owner_committee_id: uuid.UUID | None = None,
) -> ScholarshipCycle:
    now = timezone.now()
    return cycles.create_cycle(
        coordinator,
        label=f"Intake {next(_serial)}",
        opens_on=None,
        closes_on=None,
        min_required_reviews=reviews_needed,
        required_checklist_keys=list(checklist),
        owner_committee_id=owner_committee_id,
        score_visibility_policy=visibility,
        now=now,
    )


def draft_rules(cycle: ScholarshipCycle, written: Rules = RULES, *, by: AppUser | None = None) -> RubricVersion:
    author = by or person(Role.SCHOLARSHIP_COORDINATOR)
    return draft_rubric(author, cycle.pk, written, dpia_reference_code=ASSESSMENT, now=timezone.now())


def open_cycle(coordinator: AppUser, written: Rules = RULES, **settings: Any) -> ScholarshipCycle:
    """Rules written by someone else, and put into force by the coordinator."""
    cycle = new_cycle(coordinator, **settings)
    rubric = draft_rules(cycle, written)
    return open_with_rules(
        coordinator,
        cycle.pk,
        rubric_id=rubric.pk,
        rubric_version=rubric.version,
        expected=match(cycle.version),
        now=timezone.now(),
    )


def new_office(*, reviews_needed: int = 1, checklist: Sequence[str] = ()) -> Office:
    coordinator = person(Role.SCHOLARSHIP_COORDINATOR)
    return Office(
        coordinator=coordinator,
        reviewer=person(Role.SCHOLARSHIP_REVIEWER),
        approver=person(Role.SCHOLARSHIP_APPROVER),
        graduate=new_graduate(),
        cycle=open_cycle(coordinator, reviews_needed=reviews_needed, checklist=checklist),
    )


def set_status(graduate_id: uuid.UUID, status: str) -> None:
    with rls_transaction(SYSTEM_CONTEXT):
        Beneficiary.objects.filter(pk=graduate_id).update(status=status)


def record(graduate: Graduate) -> Beneficiary:
    with rls_transaction(SYSTEM_CONTEXT):
        return Beneficiary.objects.get(pk=graduate.id)


def merge(source: Graduate, target: Graduate) -> None:
    """The account of the record kept stays linked, because two linked records are never merged."""
    with rls_transaction(SYSTEM_CONTEXT):
        Beneficiary.objects.filter(pk=source.id).update(user=None)
    gone, kept = record(source), record(target)
    asked = merges.request_merge(
        staff(Role.RECORDS_STEWARD),
        gone.pk,
        kept.pk,
        source_version=gone.version,
        target_version=kept.version,
        reason="Same person",
    )
    merges.approve_merge(staff(Role.SYSTEM_ADMIN), asked.pk)


def fresh(app: ScholarshipApplication) -> ScholarshipApplication:
    with rls_transaction(SYSTEM_CONTEXT):
        return ScholarshipApplication.objects.get(pk=app.pk)


def assignment_of(app: ScholarshipApplication, reviewer: AppUser) -> ReviewAssignment:
    with rls_transaction(SYSTEM_CONTEXT):
        return ReviewAssignment.objects.get(application=app, reviewer=reviewer)


def add_conflict(app: ScholarshipApplication, user: AppUser, *, by: AppUser | None = None) -> ScholarshipConflict:
    """Written past the service, for someone the service would not let declare one."""
    author = by or user
    context = context_of(author)
    assert context is not None
    with rls_transaction(context.as_system()):
        return ScholarshipConflict.objects.create(
            application=app,
            user=user,
            declared_by=author,
            reason=seal(app, REASON),
            application_state=app.state,
            application_version=app.version,
        )


def latest_review(app: ScholarshipApplication) -> ScholarshipReview:
    with rls_transaction(SYSTEM_CONTEXT):
        return ScholarshipReview.objects.filter(application=app).order_by("-submitted_at")[0]


def award_of(app: ScholarshipApplication) -> ScholarshipAward:
    with rls_transaction(SYSTEM_CONTEXT):
        return ScholarshipAward.objects.get(application=app)


def send(
    client: Client,
    method: str,
    path: str,
    body: object | None = None,
    *,
    version: int | None = None,
    key: str | None = None,
) -> Any:
    headers = {"Idempotency-Key": key or uuid.uuid4().hex}
    if version is not None:
        headers["If-Match"] = f'"{version}"'
    return client.generic(
        method,
        f"/api/v1/{path}",
        _json(body if body is not None else {}),
        content_type="application/json",
        headers=headers,
    )


def _json(body: object) -> str:
    return json.dumps(body, default=str)


def later(**delta: float) -> datetime:
    return timezone.now() + timedelta(**delta)


def run_together(tasks: Sequence[Callable[[], object]]) -> list[str]:
    """Run every task on its own connection from one starting line. Gives "ok" or the error's name for each."""
    barrier = threading.Barrier(len(tasks))
    outcomes = ["missing"] * len(tasks)

    def work(index: int, task: Callable[[], object]) -> None:
        try:
            connection.ensure_connection()
            barrier.wait(timeout=20)
            task()
            outcomes[index] = "ok"
        except Exception as error:
            outcomes[index] = type(error).__name__
        finally:
            connection.close()

    threads = [threading.Thread(target=work, args=(index, task)) for index, task in enumerate(tasks)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    return outcomes


def evaluations_of(app: ScholarshipApplication) -> list[EligibilityEvaluation]:
    with rls_transaction(SYSTEM_CONTEXT):
        rows = EligibilityEvaluation.objects.filter(application=app).order_by("evaluation_sequence")
        return list(rows.select_related("rubric_version", "fact_snapshot"))


def amend(office: Office, by: AppUser, written: Rules = STRICTER) -> RubricAmendmentRequest:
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


def approve_change(office: Office, by: AppUser, row: RubricAmendmentRequest) -> RubricAmendmentRequest:
    return amendments.approve_amendment(by, office.cycle.pk, row.pk, expected=match(row.version), now=timezone.now())


def attest(user: AppUser, graduate_id: uuid.UUID, value: FactValue = "full", **more: Any) -> BeneficiaryFactAttestation:
    fields: dict[str, Any] = {"fact_key": "attestation.fee_need_band", "effective_on": date(2026, 1, 5), **more}
    return attestations.attest_fact(
        user,
        graduate_id,
        attestations.Attested(value=value, **fields),
        now=timezone.now(),
    )

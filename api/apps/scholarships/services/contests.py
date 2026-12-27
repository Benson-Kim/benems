"""What an applicant is told about how the rules judged them, and their right to have a person look again.

An applicant learns the outcome, the kinds of facts behind it and how much each kind counts. They never learn a limit,
a score, a rank or a rule.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime

from django.db import IntegrityError, transaction
from django.db.models import F, QuerySet

from apps.identity.domain.policy import Action, ScopeRef
from apps.identity.domain.roles import ScopeType
from apps.identity.models import AppUser
from apps.platform.domain.errors import NotFoundError, ValidationError
from apps.platform.http.etag import IfMatch
from apps.platform.records import breaks
from apps.platform.services.paging import CursorPage, Keyset, cursor_page
from apps.platform.services.sensitive_reads import guard_sensitive_read
from apps.scholarships.adapters.graduate_directory import graduate_directory
from apps.scholarships.domain.enums import ContestState
from apps.scholarships.domain.errors import DuplicateContestError, InvalidTransitionError, StaleCaseError
from apps.scholarships.domain.rubric import GateOutcome, categories_of
from apps.scholarships.domain.rules import contest_due_on
from apps.scholarships.models import (
    EligibilityContestRequest,
    EligibilityEvaluation,
    ScholarshipApplication,
)
from apps.scholarships.services.case_text import read_codes, reveal, seal, seal_codes
from apps.scholarships.services.context import (
    APPLICATION,
    Caller,
    Notice,
    TookPart,
    finish,
    graduate_users,
    lock_case,
    own_applications,
    reading,
    staff_applications,
    writing,
)
from apps.scholarships.services.evaluations import evaluate_case, latest_evaluation, read_details
from apps.scholarships.services.queries import UNKNOWN_GRADUATE

ONE_PER_RESULT = "scholarships_eligibilitycontestrequest_evaluation_id_key"
CONTEST_ANSWERED = "scholarship.contest_answered"
OLDEST_FIRST = Keyset("scholarships.contests", ("submitted_at", "id"))
REASONS_ROOM = 512


@dataclass(frozen=True, slots=True)
class ContestView:
    state: ContestState
    submitted_at: datetime
    due_on: date
    resolution_note: str


@dataclass(frozen=True, slots=True)
class EligibilitySummary:
    evaluation_id: uuid.UUID | None
    outcome: GateOutcome | None
    # None once the person was erased.
    reasons: list[str] | None
    weights: dict[str, int]
    evaluated_at: datetime | None
    can_contest: bool
    # The latest request, which may be about an earlier result.
    contest: ContestView | None


def _reasons(app: ScholarshipApplication, evaluation: EligibilityEvaluation) -> list[str] | None:
    reveal([(app.beneficiary_id, evaluation)])
    details = read_details(evaluation)
    return categories_of(details.reasons) if details else None


def _may_be_contested(evaluation: EligibilityEvaluation) -> bool:
    return evaluation.gate_outcome != GateOutcome.ELIGIBLE.value


def eligibility_summary(user: AppUser, application_id: uuid.UUID, *, now: datetime) -> EligibilitySummary:
    """Only for the applicant. Staff who preview the portal read scores on their own pages, where each cycle's rules
    on who may see them hold."""
    with reading(user, now) as caller:
        app = own_applications(caller).filter(pk=application_id).first()
        if app is None:
            raise NotFoundError("Application not found.")
        with caller.elevated():
            evaluation = latest_evaluation(app.pk)
            contest = EligibilityContestRequest.objects.filter(application=app).order_by("-submitted_at").first()
        if contest is not None:
            reveal([(app.beneficiary_id, contest)])
        guard_sensitive_read(actor_id=user.pk, resource_type=APPLICATION, record_ids=[app.pk], now=now)
        reasons = _reasons(app, evaluation) if evaluation else []
        is_contested = evaluation is not None and contest is not None and contest.evaluation_id == evaluation.pk
        return EligibilitySummary(
            evaluation_id=evaluation.pk if evaluation else None,
            outcome=GateOutcome(evaluation.gate_outcome) if evaluation else None,
            reasons=reasons,
            weights=evaluation.rubric_version.rubric.category_weights() if evaluation else {},
            evaluated_at=evaluation.evaluated_at if evaluation else None,
            can_contest=(
                evaluation is not None
                and _may_be_contested(evaluation)
                and not is_contested
                # Nothing more can be written about someone erased.
                and reasons is not None
            ),
            contest=ContestView(
                ContestState(contest.state), contest.submitted_at, contest.due_on, contest.sealed_resolution_note
            )
            if contest
            else None,
        )


def submit_contest(
    user: AppUser,
    application_id: uuid.UUID,
    *,
    evaluation_id: uuid.UUID,
    reasons: Sequence[str],
    statement: str,
    now: datetime,
) -> EligibilityContestRequest:
    with writing(user, now) as caller:
        case = lock_case(caller, application_id, own_applications)
        app = case.application
        decision = caller.authorize(
            Action.PORTAL_SCHOLARSHIP_WRITE, scope=ScopeRef(ScopeType.GRADUATE, scope_id=app.beneficiary_id)
        )
        with caller.elevated():
            evaluation = latest_evaluation(app.pk)
        if evaluation is None or evaluation.pk != evaluation_id:
            raise StaleCaseError("Your result changed since you loaded this page.")
        if not _may_be_contested(evaluation):
            raise InvalidTransitionError("This result found you eligible, so there is nothing to look at again.")
        if not set(reasons) <= set(_reasons(app, evaluation) or ()):
            raise ValidationError("Choose among the reasons given for this result.")
        contest = EligibilityContestRequest(
            application=app,
            evaluation=evaluation,
            sealed_reasons=seal_codes(app.beneficiary_id, {"reasons": sorted(set(reasons))}, room=REASONS_ROOM),
            sealed_applicant_statement=seal(app, statement),
            submitted_by=user,
            submitted_at=now,
            due_on=contest_due_on(now),
        )
        try:
            with caller.elevated(), transaction.atomic():
                contest.save(force_insert=True)
        except IntegrityError as error:
            if not breaks(error, ONE_PER_RESULT):
                raise
            raise DuplicateContestError() from None
        finish(
            caller,
            decision,
            "scholarship.contest.submit",
            APPLICATION,
            app.pk,
            {"contest_id": str(contest.pk), "due_on": contest.due_on.isoformat()},
        )
        return contest


@dataclass(frozen=True, slots=True)
class ContestRow:
    contest: EligibilityContestRequest
    reference_code: str
    cycle_label: str
    graduate_name: str
    outcome: GateOutcome
    # None once the person was erased.
    reasons: list[str] | None


def _answerable(caller: Caller) -> QuerySet[EligibilityContestRequest]:
    """Requests about cases the caller has no part in."""
    return EligibilityContestRequest.objects.filter(
        ~TookPart(F("application_id")), application__in=staff_applications(caller)
    )


def list_contests(
    user: AppUser, *, state: ContestState | None, cursor: str | None, limit: int, now: datetime
) -> CursorPage[ContestRow]:
    """Only what the caller may answer, the one waiting longest first."""
    with reading(user, now) as caller:
        caller.authorize(Action.SCHOLARSHIP_RECONSIDER)
        contests = _answerable(caller).select_related("application__cycle")
        if state is not None:
            contests = contests.filter(state=state.value)
        page = cursor_page(contests, OLDEST_FIRST, cursor=cursor, limit=limit)
        with caller.elevated():
            outcomes = dict(
                EligibilityEvaluation.objects.filter(
                    pk__in=[contest.evaluation_id for contest in page.items]
                ).values_list("pk", "gate_outcome")
            )
        reveal((contest.application.beneficiary_id, contest) for contest in page.items)
        names = graduate_directory().get_many({contest.application.beneficiary_id for contest in page.items})
        guard_sensitive_read(
            actor_id=user.pk,
            resource_type=APPLICATION,
            record_ids={contest.application_id for contest in page.items},
            now=now,
        )
        rows = []
        for contest in page.items:
            app = contest.application
            codes = read_codes(contest.sealed_reasons)
            graduate = names.get(app.beneficiary_id)
            rows.append(
                ContestRow(
                    contest,
                    app.reference_code,
                    app.cycle.label,
                    graduate.display_name if graduate else UNKNOWN_GRADUATE,
                    GateOutcome(outcomes[contest.evaluation_id]),
                    codes["reasons"] if codes else None,
                )
            )
        return CursorPage(rows, page.next_cursor)


def answer_contest(
    user: AppUser,
    contest_id: uuid.UUID,
    outcome: ContestState,
    *,
    note: str,
    expected: IfMatch,
    now: datetime,
) -> EligibilityContestRequest:
    """``REASSESSED`` judges the application again from its facts as they are now, once staff have put them right."""
    if outcome == ContestState.OPEN:
        raise ValidationError("Say whether the result stands or the application was judged again.")
    with writing(user, now) as caller:
        decision = caller.authorize(Action.SCHOLARSHIP_RECONSIDER)
        application_id = (
            EligibilityContestRequest.objects.filter(pk=contest_id).values_list("application_id", flat=True).first()
        )
        if application_id is None:
            raise NotFoundError("Request not found.")
        case = lock_case(caller, application_id, staff_applications)
        app = case.application
        # Asked under the lock, so nobody is given a part in the case between the check and the answer.
        if not _answerable(caller).filter(pk=contest_id).exists():
            raise NotFoundError("Request not found.")
        with caller.elevated():
            contest = EligibilityContestRequest.objects.select_for_update().get(pk=contest_id)
        expected.check(contest.version)
        if contest.state != ContestState.OPEN.value:
            raise InvalidTransitionError("This request has already been answered.")
        contest.resolve(outcome, user, seal(app, note), now)
        with caller.elevated():
            contest.save()
        if outcome == ContestState.REASSESSED and evaluate_case(case, on_request=True) is None:
            raise InvalidTransitionError(
                "This application is no longer being judged. Reopen its decision first, or keep the result."
            )
        finish(
            caller,
            decision,
            "scholarship.contest.answer",
            APPLICATION,
            app.pk,
            {"contest_id": str(contest.pk), "state": contest.state},
            application_id=app.pk,
            notices=[Notice(CONTEST_ANSWERED, person) for person in graduate_users(caller, app.beneficiary_id)],
        )
        return contest

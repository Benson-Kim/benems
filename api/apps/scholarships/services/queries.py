"""What each page of the scholarship module reads.

Every query runs in the caller's own context, so row-level security decides what counts as well as what
shows. Staff reads leave out any case the caller is recused from, and portal reads hold only what a graduate
may know: never who reviewed or decided, nor that a case is ready for a decision.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime

from django.db.models import Count, F, Prefetch, Q, QuerySet

from apps.identity.domain.policy import RULES, Action, Actor, AuthorizationContext, evaluate_policy
from apps.identity.models import AppUser, RoleGrant
from apps.identity.services.authorization import grant_facts
from apps.platform.domain.errors import NotFoundError, PermissionDeniedError
from apps.platform.services.paging import CursorPage, Keyset, cursor_page
from apps.platform.services.sensitive_reads import guard_sensitive_read
from apps.scholarships.adapters.graduate_directory import graduate_directory
from apps.scholarships.adapters.policy_gate import policy_gate
from apps.scholarships.domain import rules
from apps.scholarships.domain.enums import (
    ApplicationState,
    AssignmentState,
    AwardAction,
    AwardState,
    CycleState,
    OpenQuestion,
    RevisionKind,
)
from apps.scholarships.domain.ports import GraduateSnapshot
from apps.scholarships.models import (
    ApplicationChecklistItem,
    AwardTransition,
    ReviewAssignment,
    ScholarshipApplication,
    ScholarshipAward,
    ScholarshipCycle,
    ScholarshipDecision,
    ScholarshipReview,
    ScholarshipRevision,
)
from apps.scholarships.services.case_text import reveal, reveal_case
from apps.scholarships.services.context import (
    APPLICATION,
    AWARD,
    Caller,
    Impartial,
    assigned_to,
    granted_graduate_ids,
    informed_people,
    open_question,
    own_applications,
    own_graduate_ids,
    reading,
    recused_people,
    reviews_that_may_follow_a_score,
    staff_applications,
    staff_awards,
)

MAX_NAME_MATCHES = 200
MAX_REVIEWER_CHOICES = 200
MAX_WORKLOAD_ROWS = 100
UNKNOWN_GRADUATE = "Unknown graduate"
MAX_AWARD_STEPS = 100


def _keyset(resource: str, caller: Caller, filters: Mapping[str, object], ordering: tuple[str, ...]) -> Keyset:
    """A cursor works only for the person, list, filters and order it was made for."""
    canonical = json.dumps({name: str(value) for name, value in filters.items() if value is not None}, sort_keys=True)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:32]
    return Keyset(f"scholarships.{resource}.{caller.user.pk}.{digest}", ordering)


def _names(graduate_ids: Iterable[uuid.UUID]) -> Mapping[uuid.UUID, GraduateSnapshot]:
    return graduate_directory().get_many(graduate_ids)


def _name(names: Mapping[uuid.UUID, GraduateSnapshot], graduate_id: uuid.UUID) -> str:
    found = names.get(graduate_id)
    return found.display_name if found else UNKNOWN_GRADUATE


def _assignments(caller: Caller) -> QuerySet[ReviewAssignment]:
    """Reviewers know who else reviews only as case staff do."""
    every = ReviewAssignment.objects.all()
    return every if caller.is_case_staff() else every.filter(reviewer=caller.user)


def person_name(user: AppUser) -> str:
    return user.display_name or user.email


# --- Cycles ---------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class CycleFilters:
    state: CycleState | None = None


def list_cycles(
    user: AppUser, filters: CycleFilters, *, cursor: str | None, limit: int, now: datetime
) -> CursorPage[ScholarshipCycle]:
    with reading(user, now) as caller:
        caller.authorize(Action.SCHOLARSHIP_VIEW)
        cycles = ScholarshipCycle.objects.all()
        if filters.state is not None:
            cycles = cycles.filter(state=filters.state.value)
        keyset = _keyset("cycles", caller, {"state": filters.state}, ("-created_at", "-id"))
        return cursor_page(cycles, keyset, cursor=cursor, limit=limit)


def get_cycle(user: AppUser, cycle_id: uuid.UUID, *, now: datetime) -> ScholarshipCycle:
    with reading(user, now) as caller:
        caller.authorize(Action.SCHOLARSHIP_VIEW)
        cycle = ScholarshipCycle.objects.filter(pk=cycle_id).first()
        if cycle is None:
            raise NotFoundError("Scholarship cycle not found.")
        return cycle


# --- Summary --------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class OpenCycle:
    id: uuid.UUID
    label: str
    opens_on: date | None
    closes_on: date | None


@dataclass(frozen=True, slots=True)
class WorkloadRow:
    reviewer_id: uuid.UUID
    reviewer_name: str
    open_assignments: int


@dataclass(frozen=True, slots=True)
class Summary:
    decisions_enabled: bool
    as_of: date
    open_cycle: OpenCycle | None
    in_review: int
    decision_ready: int
    active_holders: int
    active_incomplete_dates: int
    workload: list[WorkloadRow]


def _open_cycle(cycle: ScholarshipCycle) -> OpenCycle:
    return OpenCycle(cycle.pk, cycle.label, cycle.opens_on, cycle.closes_on)


def summary(user: AppUser, *, now: datetime) -> Summary:
    today = rules.programme_date(now)
    with reading(user, now) as caller:
        caller.authorize(Action.SCHOLARSHIP_VIEW)
        states = {
            row["state"]: row["total"] for row in staff_applications(caller).values("state").annotate(total=Count("id"))
        }
        active = Q(state=AwardState.ACTIVE.value)
        awards = staff_awards(caller)
        holders = set(
            awards.filter(ScholarshipAward.running(today)).values_list("application__beneficiary_id", flat=True)
        )
        workload = (
            _assignments(caller)
            .filter(
                Impartial(F("application_id")),
                state=AssignmentState.ASSIGNED.value,
                application__state__in=[state.value for state in rules.UNDECIDED],
            )
            .values("reviewer_id")
            .annotate(total=Count("id"))
            .order_by("-total", "reviewer_id")[:MAX_WORKLOAD_ROWS]
        )
        with caller.elevated():
            reviewers = AppUser.objects.in_bulk([row["reviewer_id"] for row in workload])
        cycle = ScholarshipCycle.objects.filter(state=CycleState.OPEN.value).order_by("-created_at", "-id").first()
        return Summary(
            decisions_enabled=policy_gate().decisions_enabled(),
            as_of=today,
            open_cycle=_open_cycle(cycle) if cycle else None,
            in_review=sum(
                states.get(state, 0) for state in (ApplicationState.SUBMITTED, ApplicationState.UNDER_REVIEW)
            ),
            decision_ready=states.get(ApplicationState.DECISION_READY.value, 0),
            active_holders=graduate_directory().count_people(holders),
            active_incomplete_dates=awards.filter(
                active & (Q(starts_on__isnull=True) | Q(ends_on__isnull=True))
            ).count(),
            workload=[
                WorkloadRow(row["reviewer_id"], person_name(reviewers[row["reviewer_id"]]), row["total"])
                for row in workload
            ],
        )


# --- Applications ---------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ApplicationFilters:
    search: str | None = None
    cycle_id: uuid.UUID | None = None
    state: ApplicationState | None = None
    graduate_id: uuid.UUID | None = None
    assigned_to_me: bool = False
    sort: str = "-created_at"

    def as_mapping(self) -> dict[str, object]:
        return {
            "search": self.search,
            "cycle_id": self.cycle_id,
            "state": self.state,
            "graduate_id": self.graduate_id,
            "assigned_to_me": self.assigned_to_me,
            "sort": self.sort,
        }


SORTS: Mapping[str, tuple[str, ...]] = {
    "-created_at": ("-created_at", "-id"),
    "created_at": ("created_at", "id"),
    "reference_code": ("reference_code",),
    "-reference_code": ("-reference_code",),
}


@dataclass(frozen=True, slots=True)
class ApplicationRow:
    application: ScholarshipApplication
    graduate_name: str
    is_assigned_to_me: bool


def _matching(applications: QuerySet[ScholarshipApplication], search: str) -> QuerySet[ScholarshipApplication]:
    named = graduate_directory().search(search, MAX_NAME_MATCHES)
    return applications.filter(Q(reference_code__icontains=search) | Q(beneficiary__in=named))


def list_applications(
    user: AppUser, filters: ApplicationFilters, *, cursor: str | None, limit: int, now: datetime
) -> tuple[list[ApplicationRow], str | None]:
    with reading(user, now) as caller:
        caller.authorize(Action.SCHOLARSHIP_VIEW)
        applications = staff_applications(caller).select_related("cycle")
        if filters.search:
            applications = _matching(applications, filters.search)
        if filters.cycle_id is not None:
            applications = applications.filter(cycle_id=filters.cycle_id)
        if filters.state is not None:
            applications = applications.filter(state=filters.state.value)
        if filters.graduate_id is not None:
            person = graduate_directory().person(filters.graduate_id)
            applications = applications.filter(beneficiary__in=person.record_ids)
        if filters.assigned_to_me:
            applications = applications.filter(assigned_to(user))
        keyset = _keyset("applications", caller, filters.as_mapping(), SORTS[filters.sort])
        page = cursor_page(applications, keyset, cursor=cursor, limit=limit)
        names = _names(item.beneficiary_id for item in page.items)
        assigned = set(
            ReviewAssignment.objects.filter(
                application__in=[item.pk for item in page.items],
                reviewer=user,
                state=AssignmentState.ASSIGNED.value,
            ).values_list("application_id", flat=True)
        )
        reveal((item.beneficiary_id, item) for item in page.items)
        rows = [ApplicationRow(item, _name(names, item.beneficiary_id), item.pk in assigned) for item in page.items]
        guard_sensitive_read(
            actor_id=user.pk, resource_type=APPLICATION, record_ids=[item.pk for item in page.items], now=now
        )
        return rows, page.next_cursor


@dataclass(frozen=True, slots=True)
class Viewer:
    """What the caller's authority covers. Each action is checked again when it is taken."""

    can_manage: bool
    can_recommend: bool
    can_decide: bool
    can_reconsider: bool
    can_view_decisions: bool
    reviewed_this_case: bool
    assignment_id: uuid.UUID | None
    assignment_version: int | None


@dataclass(frozen=True, slots=True)
class ApplicationDetail:
    application: ScholarshipApplication
    graduate_name: str
    enrollment_label: str
    checklist: list[ApplicationChecklistItem]
    revisions: list[ScholarshipRevision]
    assignments: list[ReviewAssignment]
    reviews: list[ScholarshipReview]
    current_review_ids: frozenset[uuid.UUID]
    # Those whose author could already read a score of this case.
    informed_review_ids: frozenset[uuid.UUID]
    open_question: OpenQuestion
    award: ScholarshipAward | None
    viewer: Viewer
    decisions_enabled: bool


def _current(
    reviews: list[ScholarshipReview],
    assignments: list[ReviewAssignment],
    material_revision: int,
    recused: frozenset[uuid.UUID],
) -> frozenset[uuid.UUID]:
    """The recommendations, among those shown, that count towards a decision on the case as it stands."""
    replaced = {review.supersedes_id for review in reviews}
    states = {row.pk: AssignmentState(row.state) for row in assignments}
    return frozenset(
        review.pk
        for review in reviews
        if rules.ReviewFacts(
            review_id=review.pk,
            reviewer_id=review.reviewer_id,
            revision_number=review.revision_number,
            is_superseded=review.pk in replaced,
            assignment_state=states.get(review.assignment_id, AssignmentState.REMOVED),
            has_conflict=review.reviewer_id in recused,
        ).supports(material_revision)
    )


def _open_reviews(caller: Caller, app: ScholarshipApplication, *, owes_one: bool) -> list[ScholarshipReview]:
    """Everyone's recommendations for the staff who judge cases, once they have made any they owe; otherwise only
    their own."""
    reviews = list(app.reviews.all())
    own = [review for review in reviews if review.reviewer_id == caller.user.pk]
    has_reviewed = any(review.revision_number >= app.current_material_revision for review in own)
    return reviews if caller.may_read_reviews() and (has_reviewed or not owes_one) else own


def _revisions(caller: Caller) -> QuerySet[ScholarshipRevision]:
    """Why a case was reopened tells a reviewer how it was decided before, so only case staff read it."""
    revisions = ScholarshipRevision.objects.all()
    return revisions if caller.is_case_staff() else revisions.exclude(kind=RevisionKind.RECONSIDERATION.value)


def get_application(user: AppUser, application_id: uuid.UUID, *, now: datetime) -> ApplicationDetail:
    with reading(user, now) as caller:
        caller.authorize(Action.SCHOLARSHIP_VIEW)
        app = (
            staff_applications(caller)
            .select_related("cycle")
            .prefetch_related(
                Prefetch("checklist_items", ApplicationChecklistItem.objects.order_by("item_key")),
                Prefetch("revisions", _revisions(caller).order_by("-revision_number")),
                Prefetch("assignments", _assignments(caller).order_by("assigned_at", "pk")),
                Prefetch("reviews", ScholarshipReview.objects.order_by("-submitted_at", "-revision_number")),
            )
            .filter(pk=application_id)
            .first()
        )
        if app is None:
            raise NotFoundError("Application not found.")
        caller.attach_people(
            [app], "checklist_items__verified_by", "revisions__created_by", "assignments__reviewer", "reviews__reviewer"
        )
        directory = graduate_directory()
        graduate = directory.get(app.beneficiary_id)
        enrollment = directory.get_enrollment(app.enrollment_id) if app.enrollment_id else None
        assignments = list(app.assignments.all())
        mine = next(
            (row for row in assignments if row.reviewer_id == user.pk and row.state == AssignmentState.ASSIGNED), None
        )
        reviews = _open_reviews(caller, app, owes_one=mine is not None)
        has_reviewed = any(
            row.reviewer_id == user.pk and row.revision_number >= app.current_material_revision for row in reviews
        )
        # An open question says something about the result, which someone who owes a recommendation may not know.
        may_know = caller.may_read_reviews() and (mine is None or has_reviewed)
        with caller.elevated():
            recused = recused_people(app)
            informed = reviews_that_may_follow_a_score(app, reviews, now)
            question = open_question(app) if may_know and app.state in rules.UNDECIDED else OpenQuestion.NONE
        checklist, revisions = list(app.checklist_items.all()), list(app.revisions.all())
        award = staff_awards(caller).filter(application=app).first()
        reveal_case(app, checklist, revisions, assignments, reviews, [award])
        detail = ApplicationDetail(
            application=app,
            graduate_name=graduate.display_name if graduate else UNKNOWN_GRADUATE,
            enrollment_label=enrollment.label if enrollment else "",
            checklist=checklist,
            revisions=revisions,
            assignments=assignments,
            reviews=reviews,
            current_review_ids=_current(reviews, assignments, app.current_material_revision, recused),
            informed_review_ids=informed,
            open_question=question,
            award=award,
            viewer=Viewer(
                can_manage=caller.may(Action.SCHOLARSHIP_MANAGE),
                can_recommend=mine is not None and caller.may(Action.SCHOLARSHIP_RECOMMEND),
                can_decide=caller.may(Action.SCHOLARSHIP_DECIDE),
                can_reconsider=caller.may(Action.SCHOLARSHIP_RECONSIDER),
                can_view_decisions=caller.is_case_staff(),
                reviewed_this_case=has_reviewed,
                assignment_id=mine.pk if mine else None,
                assignment_version=mine.version if mine else None,
            ),
            decisions_enabled=policy_gate().decisions_enabled(),
        )
        guard_sensitive_read(actor_id=user.pk, resource_type=APPLICATION, record_ids=[app.pk], now=now)
        return detail


@dataclass(frozen=True, slots=True)
class EligibleReviewer:
    user_id: uuid.UUID
    name: str


def _eligible_reviewers(caller: Caller, app: ScholarshipApplication) -> list[EligibleReviewer]:
    """Everyone the caller could assign now, by the same rules as assigning them."""
    context = AuthorizationContext(now=caller.now)
    with caller.elevated():
        placed = ReviewAssignment.objects.filter(application=app).exclude(state=AssignmentState.REMOVED.value)
        unavailable = {
            caller.user.pk,
            *recused_people(app),
            *informed_people(app, caller.now),
            *placed.values_list("reviewer_id", flat=True),
        }
        grants = (
            RoleGrant.objects.filter(
                role__in=[role.value for role in RULES[Action.SCHOLARSHIP_RECOMMEND].roles],
                revoked_at__isnull=True,
                user__is_active=True,
                user__deactivated_at__isnull=True,
                user__recovery_pending=False,
            )
            .exclude(user_id__in=unavailable)
            .select_related("user")
            .order_by("user__display_name", "user__email", "user_id")
        )
        people: dict[uuid.UUID, EligibleReviewer] = {}
        for grant in grants:
            holder = Actor(actor_id=grant.user_id, grants=(grant_facts(grant),))
            if grant.user_id not in people and evaluate_policy(holder, Action.SCHOLARSHIP_RECOMMEND, context).allowed:
                people[grant.user_id] = EligibleReviewer(grant.user_id, person_name(grant.user))
            if len(people) == MAX_REVIEWER_CHOICES:
                break
        return list(people.values())


@dataclass(frozen=True, slots=True)
class Assignments:
    items: list[ReviewAssignment]
    eligible_reviewers: list[EligibleReviewer] = field(default_factory=list)


def list_assignments(user: AppUser, application_id: uuid.UUID, *, now: datetime) -> Assignments:
    with reading(user, now) as caller:
        caller.authorize(Action.SCHOLARSHIP_VIEW)
        app = staff_applications(caller).filter(pk=application_id).first()
        if app is None:
            raise NotFoundError("Application not found.")
        assignments = list(_assignments(caller).filter(application=app).order_by("assigned_at", "pk"))
        caller.attach_people(assignments, "reviewer")
        reveal_case(app, assignments)
        found = Assignments(
            items=assignments,
            eligible_reviewers=_eligible_reviewers(caller, app) if caller.may(Action.SCHOLARSHIP_MANAGE) else [],
        )
        guard_sensitive_read(actor_id=user.pk, resource_type=APPLICATION, record_ids=[app.pk], now=now)
        return found


def _require_case_staff(caller: Caller) -> None:
    """Reviewers judge without seeing earlier outcomes, so decisions and awards are for the wider case staff."""
    if not caller.is_case_staff():
        raise PermissionDeniedError(
            "Only scholarship staff can view decisions.", details={"policy_id": "pol.scholarship.view.v1:role-denied"}
        )


def list_decisions(user: AppUser, application_id: uuid.UUID, *, now: datetime) -> list[ScholarshipDecision]:
    with reading(user, now) as caller:
        caller.authorize(Action.SCHOLARSHIP_VIEW)
        _require_case_staff(caller)
        app = staff_applications(caller).filter(pk=application_id).first()
        if app is None:
            raise NotFoundError("Application not found.")
        decisions = list(
            ScholarshipDecision.objects.filter(application=app).order_by("-revision_number")[
                : rules.MAX_REVISIONS_PER_APPLICATION
            ]
        )
        caller.attach_people(decisions, "decided_by")
        reveal_case(app, decisions)
        guard_sensitive_read(actor_id=user.pk, resource_type=APPLICATION, record_ids=[app.pk], now=now)
        return decisions


# --- Awards ---------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class AwardFilters:
    state: AwardState | None = None
    application_id: uuid.UUID | None = None


@dataclass(frozen=True, slots=True)
class AwardRow:
    award: ScholarshipAward
    graduate_name: str
    history: list[AwardTransition] = field(default_factory=list)


def _awards(caller: Caller) -> QuerySet[ScholarshipAward]:
    return staff_awards(caller).select_related("application")


def list_awards(
    user: AppUser, filters: AwardFilters, *, cursor: str | None, limit: int, now: datetime
) -> tuple[list[AwardRow], str | None]:
    with reading(user, now) as caller:
        caller.authorize(Action.SCHOLARSHIP_VIEW)
        awards = _awards(caller)
        if filters.state is not None:
            awards = awards.filter(state=filters.state.value)
        if filters.application_id is not None:
            awards = awards.filter(application_id=filters.application_id)
        keyset = _keyset(
            "awards",
            caller,
            {"state": filters.state, "application_id": filters.application_id},
            ("-created_at", "-id"),
        )
        page = cursor_page(awards, keyset, cursor=cursor, limit=limit)
        names = _names(award.application.beneficiary_id for award in page.items)
        reveal((award.application.beneficiary_id, row) for award in page.items for row in (award, award.application))
        rows = [AwardRow(award, _name(names, award.application.beneficiary_id)) for award in page.items]
        guard_sensitive_read(
            actor_id=user.pk, resource_type=AWARD, record_ids=[award.pk for award in page.items], now=now
        )
        return rows, page.next_cursor


def get_award(user: AppUser, award_id: uuid.UUID, *, now: datetime) -> AwardRow:
    with reading(user, now) as caller:
        caller.authorize(Action.SCHOLARSHIP_VIEW)
        award = _awards(caller).filter(pk=award_id).first()
        if award is None:
            raise NotFoundError("Award not found.")
        history = list(AwardTransition.objects.filter(award=award).order_by("-sequence")[:MAX_AWARD_STEPS])
        caller.attach_people(history, "actor")
        reveal_case(award.application, [award], history)
        names = _names([award.application.beneficiary_id])
        guard_sensitive_read(actor_id=user.pk, resource_type=AWARD, record_ids=[award.pk], now=now)
        return AwardRow(award, _name(names, award.application.beneficiary_id), history)


# --- The graduate's own pages ---------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class PortalApplication:
    application: ScholarshipApplication
    state: ApplicationState
    information_request: str
    award: ScholarshipAward | None
    checklist: list[ApplicationChecklistItem]


@dataclass(frozen=True, slots=True)
class PortalPage:
    items: list[PortalApplication]
    next_cursor: str | None
    graduates: list[GraduateSnapshot]
    open_cycles: list[OpenCycle]
    is_preview: bool


def _portal_scope(caller: Caller, graduate_id: uuid.UUID | None) -> tuple[QuerySet[ScholarshipApplication], bool]:
    """The applications this page may show, and whether someone else is looking at it."""
    granted = granted_graduate_ids(caller)
    if granted and (graduate_id is None or graduate_id in granted):
        mine = own_applications(caller)
        return (mine.filter(beneficiary=graduate_id) if graduate_id else mine), False
    caller.authorize(Action.PORTAL_PREVIEW)
    previewed = staff_applications(caller).filter(archived_at__isnull=True)
    return (previewed.filter(beneficiary=graduate_id) if graduate_id else previewed.none()), True


_PORTAL_PARTS = (
    Prefetch("checklist_items", ApplicationChecklistItem.objects.order_by("item_key"), to_attr="portal_checklist"),
    Prefetch(
        "revisions",
        ScholarshipRevision.objects.filter(kind=RevisionKind.INFORMATION_REQUESTED.value).order_by("-revision_number"),
        to_attr="information_requests",
    ),
)


def _portal_views(applications: Sequence[ScholarshipApplication]) -> list[PortalApplication]:
    reveal(
        (app.beneficiary_id, row)
        for app in applications
        for row in (app, getattr(app, "award", None), *getattr(app, "information_requests", ()))
    )
    return [_portal_view(app) for app in applications]


def _portal_view(app: ScholarshipApplication) -> PortalApplication:
    requests: list[ScholarshipRevision] = getattr(app, "information_requests", [])
    waiting = app.state == ApplicationState.NEEDS_INFORMATION
    return PortalApplication(
        application=app,
        state=rules.shown_to_graduate(ApplicationState(app.state)),
        information_request=requests[0].summary if waiting and requests else "",
        award=getattr(app, "award", None),
        checklist=getattr(app, "portal_checklist", []),
    )


def list_portal_applications(
    user: AppUser, *, graduate_id: uuid.UUID | None, cursor: str | None, limit: int, now: datetime
) -> PortalPage:
    with reading(user, now) as caller:
        applications, is_preview = _portal_scope(caller, graduate_id)
        keyset = _keyset("portal", caller, {"graduate_id": graduate_id}, ("-created_at", "-id"))
        page = cursor_page(
            applications.select_related("cycle", "award").prefetch_related(*_PORTAL_PARTS),
            keyset,
            cursor=cursor,
            limit=limit,
        )
        graduates = [graduate_id] if is_preview and graduate_id else own_graduate_ids(caller)
        cycles = ScholarshipCycle.taking_applications(now).order_by("closes_on", "id")[:20]
        guard_sensitive_read(
            actor_id=user.pk, resource_type=APPLICATION, record_ids=[item.pk for item in page.items], now=now
        )
        return PortalPage(
            items=_portal_views(page.items),
            next_cursor=page.next_cursor,
            graduates=sorted(_names(graduates).values(), key=lambda item: (item.display_name, item.graduate_id)),
            open_cycles=[_open_cycle(cycle) for cycle in cycles],
            is_preview=is_preview,
        )


def _find_portal_application(caller: Caller, application_id: uuid.UUID) -> ScholarshipApplication:
    """The caller's own application, or, for someone who may preview the portal, any case open to them."""
    parts = ("cycle", "award")
    app = (
        own_applications(caller)
        .select_related(*parts)
        .prefetch_related(*_PORTAL_PARTS)
        .filter(pk=application_id)
        .first()
    )
    if app is None and caller.may(Action.PORTAL_PREVIEW):
        app = (
            staff_applications(caller)
            .filter(pk=application_id, archived_at__isnull=True)
            .select_related(*parts)
            .prefetch_related(*_PORTAL_PARTS)
            .first()
        )
    if app is None:
        raise NotFoundError("Application not found.")
    return app


def get_portal_application(user: AppUser, application_id: uuid.UUID, *, now: datetime) -> PortalApplication:
    with reading(user, now) as caller:
        app = _find_portal_application(caller, application_id)
        guard_sensitive_read(actor_id=user.pk, resource_type=APPLICATION, record_ids=[app.pk], now=now)
        return _portal_views([app])[0]


@dataclass(frozen=True, slots=True)
class PortalAwardStep:
    sequence: int
    action: AwardAction
    state: AwardState
    at: datetime


def list_award_history(
    user: AppUser, application_id: uuid.UUID, *, cursor: str | None, limit: int, now: datetime
) -> tuple[list[PortalAwardStep], str | None]:
    """Oldest first. A hold is a hold: why it was placed is between staff."""
    with reading(user, now) as caller:
        app = _find_portal_application(caller, application_id)
        keyset = _keyset("award-history", caller, {"application_id": application_id}, ("sequence", "id"))
        page = cursor_page(AwardTransition.objects.filter(award__application=app), keyset, cursor=cursor, limit=limit)
        guard_sensitive_read(
            actor_id=user.pk, resource_type=AWARD, record_ids={step.award_id for step in page.items}, now=now
        )
        return [
            PortalAwardStep(
                sequence=step.sequence,
                action=(
                    AwardAction.HOLD if step.action == AwardAction.RECONSIDERATION_HOLD else AwardAction(step.action)
                ),
                state=AwardState(step.to_state),
                at=step.created_at,
            )
            for step in page.items
        ], page.next_cursor

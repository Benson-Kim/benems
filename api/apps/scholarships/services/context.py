"""How every scholarship service works: who is acting, what they may see, which locks to take and how to finish.

A write runs in the caller's own transaction context, so row-level security applies to what they find and to
the applications, reviews and decisions they add. Locks and changes to existing rows run in ``elevated``
blocks, which keep naming the caller, because a row lock needs the same rights as an update and people hold
no right to update these tables. Locks are always taken in one order: the person a legal hold is placed on, the
caller's account, the cycle, its rubric, the beneficiary of a new case, the applications by id, the assignments by id,
the award, then the key that seals the text; the audit event is written last.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from collections.abc import Set as AbstractSet
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from django.db import connection
from django.db.models import BooleanField, Exists, F, Func, Model, OuterRef, Q, QuerySet, prefetch_related_objects

from apps.identity.domain.policy import (
    RULES,
    Action,
    Actor,
    AuthorizationContext,
    PolicyDecision,
    ScopeRef,
    evaluate_policy,
)
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser, RoleGrant
from apps.identity.services.authorization import acting_role, authorize, load_actor, require_current
from apps.identity.services.compartments import bound_compartment
from apps.identity.services.locking import hold_accounts
from apps.platform.domain.errors import NotFoundError
from apps.platform.models import OutboxMessage
from apps.platform.services.audit import record_audit_event
from apps.platform.services.lock_order import LockRank, assert_lock_rank
from apps.platform.services.outbox import enqueue_outbox_event
from apps.platform.services.rls import ActorContext, rls_transaction
from apps.scholarships.adapters.graduate_directory import graduate_directory
from apps.scholarships.domain.enums import AssignmentState, ContestState, OpenQuestion, ScoreVisibility
from apps.scholarships.domain.rules import UNDECIDED, CaseEvidence, ReviewFacts
from apps.scholarships.models import (
    EligibilityContestRequest,
    EligibilityEvaluation,
    ReviewAssignment,
    ScholarshipApplication,
    ScholarshipAward,
    ScholarshipConflict,
    ScholarshipCycle,
    ScholarshipReview,
)

APPLICATION = "scholarship_application"
AWARD = "scholarship_award"
BENEFICIARY = "beneficiary"
CYCLE = "scholarship_cycle"
# Reviewers see only the cases assigned to them; everyone else who may view sees the whole programme.
CASE_STAFF_ROLES = RULES[Action.SCHOLARSHIP_VIEW].roles - {Role.SCHOLARSHIP_REVIEWER}
# A records steward keeps the files in order and has no part in judging, so reviewers' notes stay closed to them.
REVIEW_READER_ROLES = CASE_STAFF_ROLES - {Role.RECORDS_STEWARD}


@dataclass(frozen=True, slots=True)
class Caller:
    user: AppUser
    now: datetime
    context: ActorContext
    actor: Actor

    def may(self, action: Action) -> bool:
        """Whether the action is open to this person across the organization, for deciding what a page offers."""
        return evaluate_policy(self.actor, action, AuthorizationContext(now=self.now)).allowed

    def is_case_staff(self) -> bool:
        return self._holds(CASE_STAFF_ROLES)

    def may_read_reviews(self) -> bool:
        return self._holds(REVIEW_READER_ROLES)

    def _holds(self, roles: AbstractSet[Role]) -> bool:
        return any(
            grant.role in roles and grant.scope.kind == ScopeType.ORGANIZATION and grant.is_live(self.now)
            for grant in self.actor.grants
        )

    @contextmanager
    def elevated(self) -> Iterator[None]:
        with rls_transaction(self.context.as_system()):
            yield

    def attach_people(self, rows: Sequence[Model], *links: str) -> None:
        """Load the accounts that ``rows`` point at. People cannot read each other's accounts, so joining them in
        the caller's own query would drop the rows."""
        with self.elevated():
            prefetch_related_objects(rows, *links)

    def authorize(
        self,
        action: Action,
        *,
        scope: ScopeRef | None = None,
        disallow: Iterable[uuid.UUID] = (),
    ) -> PolicyDecision:
        return authorize(
            self.user,
            action,
            AuthorizationContext(
                now=self.now, required_scope=scope, disallow_actor_ids=frozenset(str(person) for person in disallow)
            ),
        )


def _check_links_at_commit() -> None:
    """An application and its first revision point at each other, as do a decision and the case it settles, so
    neither row can be checked before both exist. Writing an audit event turns that waiting off for the rest of
    the transaction, which would break a second write made in the same one."""
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL DEFERRED")


def _hold_account(user: AppUser) -> None:
    """Keep the caller's access as it is until this work commits, and refuse access that has already changed.

    Revoking a grant or closing an account updates this row, so it waits for the lock or is seen here."""
    hold_accounts(user.pk)
    require_current(user, AppUser.objects.filter(pk=user.pk).first())


@contextmanager
def reading(user: AppUser, now: datetime) -> Iterator[Caller]:
    with bound_compartment(user) as context, rls_transaction(context):
        yield Caller(user, now, context, load_actor(user))


@contextmanager
def writing(user: AppUser, now: datetime, *, before: Callable[[], None] | None = None) -> Iterator[Caller]:
    """``before`` takes the locks that come before an account's, and answers nothing: access is not checked yet."""
    with bound_compartment(user) as context, rls_transaction(context):
        _check_links_at_commit()
        if before is not None:
            before()
        _hold_account(user)
        yield Caller(user, now, context, load_actor(user))


class _AskedOfCaller(Func):
    template = "(SELECT %(function)s(%(expressions)s))"
    output_field = BooleanField()


class MayReadScores(_AskedOfCaller):
    """Whether the caller may read what the rules made of an application. The row policy asks the same function."""

    function = "scholarships_actor_can_read_evaluation"


class HasCycleConflict(_AskedOfCaller):
    """Whether the caller has a conflict of interest with any application in a cycle."""

    function = "scholarships_actor_has_cycle_conflict"


class TookPart(_AskedOfCaller):
    """Whether the caller was asked to review an application, decided it, or put anything on record that it is judged
    by."""

    function = "scholarships_actor_took_part"


class _SomeoneCanAnswer(_AskedOfCaller):
    """Whether anybody has the authority to answer a request about an application, and no part in it."""

    function = "scholarships_someone_can_answer"


def has_cycle_conflict(cycle_id: uuid.UUID) -> bool:
    return bool(ScholarshipCycle.objects.filter(pk=cycle_id).values_list(HasCycleConflict(F("id")), flat=True).first())


def has_person_conflict(graduate_id: uuid.UUID) -> bool:
    """Whether the caller is this person, or has declared a conflict of interest on any application of theirs."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT scholarships_actor_has_person_conflict(%s)", [graduate_id])
        return bool(cursor.fetchone()[0])


# --- What each audience may find ------------------------------------------------------------------


class Impartial(Func):
    """True when the caller has no conflict of interest with the application. Their recusals are looked up once."""

    function = "app_recused_scholarship_ids"
    template = "(%(expressions)s <> ALL ((SELECT %(function)s())::uuid[]))"
    output_field = BooleanField()


# Someone can be staff and also a graduate. Row-level security shows them the rows of both, so each audience
# asks for its own: staff never work on a case of their own, and a graduate's pages never list other cases.
type Audience = Callable[[Caller], QuerySet[ScholarshipApplication]]


def assigned_to(user: AppUser) -> Exists:
    return Exists(
        ReviewAssignment.objects.filter(
            application_id=OuterRef("pk"), reviewer_id=user.pk, state=AssignmentState.ASSIGNED.value
        )
    )


def staff_applications(caller: Caller) -> QuerySet[ScholarshipApplication]:
    """Every case for case staff, assigned cases for a reviewer, and never one the caller has a conflict with."""
    applications = ScholarshipApplication.objects.filter(Impartial(F("id")))
    return applications if caller.is_case_staff() else applications.filter(assigned_to(caller.user))


def staff_awards(caller: Caller) -> QuerySet[ScholarshipAward]:
    if not caller.is_case_staff():
        return ScholarshipAward.objects.none()
    return ScholarshipAward.objects.filter(Impartial(F("application_id")))


def granted_graduate_ids(caller: Caller) -> frozenset[uuid.UUID]:
    """The graduates this person has live access as. Their account may not be linked to the record, or not any more."""
    return frozenset(
        grant.scope.scope_id
        for grant in caller.actor.grants
        if grant.role == Role.GRADUATE
        and grant.scope.kind == ScopeType.GRADUATE
        and grant.scope.scope_id is not None
        and grant.is_live(caller.now)
    )


def own_graduate_ids(caller: Caller) -> frozenset[uuid.UUID]:
    """The graduates this person is: live access as the graduate, and an account linked to the record."""
    granted = granted_graduate_ids(caller)
    return granted & graduate_directory().records_of(caller.user.pk) if granted else granted


def own_applications(caller: Caller) -> QuerySet[ScholarshipApplication]:
    return ScholarshipApplication.objects.filter(beneficiary__in=own_graduate_ids(caller), archived_at__isnull=True)


# --- Locks ----------------------------------------------------------------------------------------


@dataclass(slots=True)
class LockedCase:
    """An application held for change, with everything recorded about it that a rule needs."""

    caller: Caller
    application: ScholarshipApplication
    cycle: ScholarshipCycle
    audience: Audience
    assignments: list[ReviewAssignment] = field(default_factory=list)

    def evidence(self, *, recusing: uuid.UUID | None = None) -> CaseEvidence:
        """``recusing`` is about to declare a conflict, and already counts as having one."""
        with self.caller.elevated():
            app = self.application
            conflicted = recused_people(app) | ({recusing} if recusing else frozenset())
            checklist = tuple(item.facts for item in app.checklist_items.order_by("item_key"))
            states = {row.pk: AssignmentState(row.state) for row in self.assignments}
            reviews = ScholarshipReview.objects.filter(application=app).select_related("superseded_by")
            return CaseEvidence(
                min_required_reviews=self.cycle.min_required_reviews,
                active_assignments=sum(state == AssignmentState.ASSIGNED for state in states.values()),
                reviews=tuple(
                    ReviewFacts(
                        review_id=review.pk,
                        reviewer_id=review.reviewer_id,
                        revision_number=review.revision_number,
                        is_superseded=getattr(review, "superseded_by", None) is not None,
                        assignment_state=states[review.assignment_id],
                        has_conflict=review.reviewer_id in conflicted,
                    )
                    for review in reviews
                ),
                checklist=checklist,
            )

    def award(self) -> ScholarshipAward | None:
        with self.caller.elevated():
            return ScholarshipAward.objects.select_for_update().filter(application=self.application).first()

    def save(self) -> None:
        with self.caller.elevated():
            self.application.save()

    def award_changed(self) -> None:
        """Count the change on the application too: both its pages show the award, so a decision made from an
        older page is refused."""
        self.application.count_award_change(self.caller.now)
        self.save()


def recused_people(app: ScholarshipApplication) -> frozenset[uuid.UUID]:
    """Everyone with a declared conflict, and everyone ever given access as this graduate. Needs system rights."""
    declared = ScholarshipConflict.objects.filter(application=app).values_list("user_id", flat=True)
    return frozenset(declared) | linked_people(app.beneficiary_id)


def linked_people(graduate_id: uuid.UUID) -> frozenset[uuid.UUID]:
    """Everyone ever given access as this graduate, under any record merged with this one, and whoever holds an
    account linked to one now. Needs system rights."""
    person = graduate_directory().person(graduate_id)
    granted = RoleGrant.objects.filter(
        role=Role.GRADUATE.value, scope_type=ScopeType.GRADUATE.value, scope_id__in=person.record_ids
    )
    return person.account_ids | frozenset(granted.values_list("user_id", flat=True))


def informed_people(app: ScholarshipApplication, now: datetime) -> frozenset[uuid.UUID]:
    """Everyone whose access opened a recommendation already made on the case as it stands, or a score that the cycle
    keeps from its reviewers. Needs system rights.

    Row security hides both only from staff who owe a recommendation, so someone asked to review later could have read
    them, also if they have lost that access since. A recommendation opens the score to whoever made it. A material
    change starts the judging again, but nobody forgets a score."""
    first_review = (
        ScholarshipReview.objects.filter(application=app, revision_number__gte=app.current_material_revision)
        .order_by("submitted_at")
        .values_list("submitted_at", flat=True)
        .first()
    )
    first_score = _first_hidden_score(app)
    known_since = [moment for moment in (first_review, first_score) if moment is not None]
    if not known_since:
        return frozenset()
    informed = _holders_since(REVIEW_READER_ROLES, min(known_since), now)
    if first_score is not None:
        informed |= frozenset(ScholarshipReview.objects.filter(application=app).values_list("reviewer_id", flat=True))
    return informed


def _first_hidden_score(app: ScholarshipApplication) -> datetime | None:
    """When the first score was given, if the cycle keeps scores from its reviewers."""
    return (
        EligibilityEvaluation.objects.filter(application=app, evaluation_sequence=1)
        .exclude(application__cycle__score_visibility_policy=ScoreVisibility.VISIBLE_TO_ASSIGNED_REVIEWERS.value)
        .values_list("evaluated_at", flat=True)
        .first()
    )


def _holders_since(roles: AbstractSet[Role], since: datetime, now: datetime) -> frozenset[uuid.UUID]:
    """Everyone with one of the roles across the organization at any time since then."""
    return frozenset(
        RoleGrant.objects.filter(
            Q(valid_until__isnull=True) | Q(valid_until__gt=since),
            Q(revoked_at__isnull=True) | Q(revoked_at__gt=since),
            role__in=[role.value for role in roles],
            scope_type=ScopeType.ORGANIZATION.value,
            valid_from__lte=now,
        ).values_list("user_id", flat=True)
    )


def reviews_that_may_follow_a_score(
    app: ScholarshipApplication, reviews: Iterable[ScholarshipReview], now: datetime
) -> frozenset[uuid.UUID]:
    """The recommendations whose author had recommended before, and so could already read a score of this case. Needs
    system rights."""
    first_score = _first_hidden_score(app)
    if first_score is None:
        return frozenset()
    later = [row for row in reviews if row.supersedes_id is not None and row.submitted_at >= first_score]
    if app.cycle.score_visibility_policy == ScoreVisibility.COORDINATOR_TRIAGE_ONLY.value:
        readers = _holders_since(RULES[Action.SCHOLARSHIP_MANAGE].roles, first_score, now)
        later = [row for row in later if row.reviewer_id in readers]
    return frozenset(row.pk for row in later)


def open_question(app: ScholarshipApplication) -> OpenQuestion:
    """Needs system rights."""
    asked = EligibilityContestRequest.objects.filter(application=app, state=ContestState.OPEN.value)
    can_settle = asked.values_list(_SomeoneCanAnswer(F("application_id")), flat=True).first()
    if can_settle is None:
        return OpenQuestion.NONE
    return OpenQuestion.WAITING if can_settle else OpenQuestion.NOBODY_CAN_SETTLE


def reviews_owed(caller: Caller, cycle_id: uuid.UUID) -> int:
    """How many undecided applications of a cycle the caller was asked to review and has not."""
    done = ScholarshipReview.objects.filter(
        application=OuterRef("application"),
        reviewer=caller.user,
        revision_number__gte=OuterRef("application__current_material_revision"),
    )
    return ReviewAssignment.objects.filter(
        ~Exists(done),
        reviewer=caller.user,
        state=AssignmentState.ASSIGNED.value,
        application__cycle=cycle_id,
        application__archived_at__isnull=True,
        application__state__in=[state.value for state in UNDECIDED],
    ).count()


def lock_case(
    caller: Caller,
    application_id: uuid.UUID,
    audience: Audience,
    *,
    also: Iterable[uuid.UUID | None] = (),
) -> LockedCase:
    """Find the application among what the caller may see, lock it, and check that they may still see it.

    ``also`` names other applications the change refers to; they are locked too, in one order for everyone."""
    found = audience(caller).filter(pk=application_id).values_list("cycle_id", flat=True).first()
    if found is None:
        raise NotFoundError("Application not found.")
    with caller.elevated():
        cycle = share_cycle(found)
        assert_lock_rank(LockRank.DOMAIN_AGGREGATE, "scholarship application")
        wanted = {application_id, *(other for other in also if other is not None)}
        locked = {
            row.pk: row
            for row in ScholarshipApplication.objects.select_for_update().filter(pk__in=wanted).order_by("pk")
        }
        assignments = list(
            ReviewAssignment.objects.select_for_update().filter(application_id=application_id).order_by("pk")
        )
    # A conflict declared while this request waited for the lock closes the case to them.
    if not audience(caller).filter(pk=application_id).exists():
        raise NotFoundError("Application not found.")
    return LockedCase(caller, locked[application_id], cycle, audience, assignments)


def share_cycle(cycle_id: uuid.UUID) -> ScholarshipCycle:
    """Hold the cycle open, or closed, while an application enters it. Needs system rights."""
    assert_lock_rank(LockRank.GOVERNANCE_CONTAINER, "scholarship cycle")
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 FROM scholarships_scholarshipcycle WHERE id = %s FOR SHARE", [cycle_id])
    cycle = ScholarshipCycle.objects.filter(pk=cycle_id).first()
    if cycle is None:
        raise NotFoundError("Scholarship cycle not found.")
    return cycle


# --- Finishing ------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Notice:
    """Something one person should hear about. It carries ids only; the text is written when it is sent."""

    event_type: str
    recipient_id: uuid.UUID


def graduate_users(caller: Caller, graduate_id: uuid.UUID) -> list[uuid.UUID]:
    """Whoever opens this graduate's pages now, and so may hear about their case."""
    linked = graduate_directory().person(graduate_id).account_ids
    with caller.elevated():
        return list(
            RoleGrant.objects.filter(
                Q(valid_until__isnull=True) | Q(valid_until__gt=caller.now),
                role=Role.GRADUATE.value,
                scope_type=ScopeType.GRADUATE.value,
                scope_id=graduate_id,
                user__in=linked,
                revoked_at__isnull=True,
                valid_from__lte=caller.now,
                user__is_active=True,
                user__deactivated_at__isnull=True,
                user__recovery_pending=False,
            )
            .order_by("user_id")
            .values_list("user_id", flat=True)
            .distinct()
        )


def _announce(caller: Caller, application_id: uuid.UUID, notices: Iterable[Notice]) -> None:
    """Queue each notice unless the same one is still waiting to go out."""
    for notice in notices:
        payload = {"application_id": str(application_id), "recipient_id": str(notice.recipient_id)}
        with caller.elevated():
            waiting = OutboxMessage.objects.filter(
                event_type=notice.event_type, status=OutboxMessage.Status.PENDING, payload__contains=payload
            ).exists()
        if not waiting:
            enqueue_outbox_event(notice.event_type, payload)


def finish(
    caller: Caller,
    decision: PolicyDecision,
    action: str,
    resource_type: str,
    resource_id: uuid.UUID,
    metadata: Mapping[str, Any],
    *,
    application_id: uuid.UUID | None = None,
    notices: Iterable[Notice] = (),
) -> None:
    if application_id is not None:
        _announce(caller, application_id, notices)
    record_audit_event(
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id),
        outcome="success",
        actor_id=caller.user.pk,
        actor_role=acting_role(decision),
        policy_id=decision.policy_id,
        metadata=metadata,
    )

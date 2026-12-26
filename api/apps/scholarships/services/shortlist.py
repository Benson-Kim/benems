"""The applications of a cycle in the order the rules put them, for those who may read their scores."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from django.db.models import Case, Exists, F, IntegerField, OuterRef, QuerySet, Value, When

from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.platform.domain.errors import NotFoundError
from apps.platform.services.paging import Page
from apps.platform.services.sensitive_reads import guard_sensitive_read
from apps.scholarships.adapters.graduate_directory import graduate_directory
from apps.scholarships.domain.enums import ApplicationState, AssignmentState, ScoreVisibility
from apps.scholarships.domain.rubric import GateOutcome
from apps.scholarships.models import (
    EligibilityEvaluation,
    ReviewAssignment,
    ScholarshipApplication,
    ScholarshipCycle,
    ScholarshipReview,
)
from apps.scholarships.services.context import APPLICATION, Caller, MayReadScores, has_cycle_conflict, reading
from apps.scholarships.services.queries import UNKNOWN_GRADUATE


@dataclass(frozen=True, slots=True)
class ShortlistRow:
    evaluation: EligibilityEvaluation
    graduate_name: str
    # Its place among the eligible, given only to someone who may see every place.
    rank: int | None


@dataclass(frozen=True, slots=True)
class Shortlist:
    items: list[ShortlistRow]
    next_offset: int | None
    ranks_shown: bool
    visibility: ScoreVisibility
    # Applications the caller was asked to review and has not, whose scores stay closed until they have.
    awaiting_my_review: int


def _current(cycle: ScholarshipCycle) -> QuerySet[EligibilityEvaluation]:
    later = EligibilityEvaluation.objects.filter(
        application=OuterRef("application"), evaluation_sequence__gt=OuterRef("evaluation_sequence")
    )
    return EligibilityEvaluation.objects.filter(
        ~Exists(later),
        rubric_version=cycle.active_rubric_version_id,
        application__cycle=cycle.pk,
        application__archived_at__isnull=True,
    ).exclude(application__state=ApplicationState.WITHDRAWN.value)


def _in_order(evaluations: QuerySet[EligibilityEvaluation]) -> QuerySet[EligibilityEvaluation]:
    """The eligible first, then those waiting for a check, then the rest. Within each, the one fixed order."""
    group = Case(
        When(gate_outcome=GateOutcome.ELIGIBLE.value, then=Value(0)),
        When(gate_outcome=GateOutcome.NEEDS_VERIFICATION.value, then=Value(1)),
        default=Value(2),
        output_field=IntegerField(),
    )
    return evaluations.order_by(
        group, "-total_score_bps", "-verified_parameter_count", "submitted_at", "application_id"
    )


def _awaiting_review(caller: Caller, cycle: ScholarshipCycle) -> int:
    done = ScholarshipReview.objects.filter(
        application=OuterRef("application"),
        reviewer=caller.user,
        revision_number__gte=OuterRef("application__current_material_revision"),
    )
    return ReviewAssignment.objects.filter(
        ~Exists(done),
        reviewer=caller.user,
        state=AssignmentState.ASSIGNED.value,
        application__cycle=cycle.pk,
        application__archived_at__isnull=True,
    ).count()


def list_shortlist(user: AppUser, cycle_id: uuid.UUID, page: Page, *, now: datetime) -> Shortlist:
    """Leaves out every application the caller may not read a score of. If there is any such, or the caller has a
    conflict in the cycle, nobody's rank is given: a gap between two ranks would show where the missing one stands."""
    with reading(user, now) as caller:
        caller.authorize(Action.SCHOLARSHIP_VIEW)
        cycle = ScholarshipCycle.objects.filter(pk=cycle_id).first()
        if cycle is None:
            raise NotFoundError("Scholarship cycle not found.")
        readable = _current(cycle).filter(MayReadScores(F("application_id")))
        with caller.elevated():
            total = _current(cycle).count()
        ranks_shown = not has_cycle_conflict(cycle_id) and readable.count() == total
        found = page.of(_in_order(readable))
        applications = ScholarshipApplication.objects.in_bulk([row.application_id for row in found.items])
        names = graduate_directory().get_many({row.beneficiary_id for row in applications.values()})
        rows = []
        for position, evaluation in enumerate(found.items, start=page.offset + 1):
            evaluation.application = applications[evaluation.application_id]
            graduate = names.get(evaluation.application.beneficiary_id)
            is_ranked = ranks_shown and evaluation.gate_outcome == GateOutcome.ELIGIBLE.value
            rows.append(
                ShortlistRow(
                    evaluation,
                    graduate.display_name if graduate else UNKNOWN_GRADUATE,
                    position if is_ranked else None,
                )
            )
        guard_sensitive_read(actor_id=user.pk, resource_type=APPLICATION, record_ids=list(applications), now=now)
        return Shortlist(
            rows,
            found.next_offset,
            ranks_shown,
            ScoreVisibility(cycle.score_visibility_policy),
            _awaiting_review(caller, cycle),
        )

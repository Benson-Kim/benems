"""How rules, their results and requests to look again are shown."""

from __future__ import annotations

from django.http import JsonResponse

from apps.identity.api.endpoints import versioned_response
from apps.identity.api.routing import respond
from apps.identity.models import AppUser
from apps.scholarships.api.schemas import contests as c
from apps.scholarships.api.schemas import rubrics as s
from apps.scholarships.domain.enums import AmendmentState, ContestState, RubricStatus
from apps.scholarships.domain.facts import FACT_CATALOG, FactCategory
from apps.scholarships.domain.rubric import GateOutcome
from apps.scholarships.models import (
    BeneficiaryFactAttestation,
    EligibilityContestRequest,
    RubricAmendmentRequest,
    RubricVersion,
)
from apps.scholarships.services.amendments import Amendments
from apps.scholarships.services.cohorts import Preview
from apps.scholarships.services.contests import ContestRow, EligibilitySummary
from apps.scholarships.services.queries import person_name
from apps.scholarships.services.rubrics import CycleRules
from apps.scholarships.services.shortlist import Shortlist, ShortlistRow

FACTS = [s.ScholarshipFact.model_validate(spec) for spec in FACT_CATALOG.values()]


def rubric_receipt(rubric: RubricVersion, status: int = 200) -> JsonResponse:
    return versioned_response(s.ScholarshipRubricReceipt.model_validate(rubric), rubric.version, status)


def rubric_list(found: CycleRules, user: AppUser) -> s.ScholarshipRubricListResponse:
    return s.ScholarshipRubricListResponse(
        items=[
            s.ScholarshipRubricItem(
                id=row.pk,
                cycle_id=row.cycle_id,
                version_number=row.version_number,
                status=RubricStatus(row.status),
                rules_sha256=row.rules_sha256,
                version=row.version,
                gates=row.gates_ast_json,
                parameters=row.parameters_json,
                dpia_reference_code=row.dpia_reference_code,
                is_mine=user.pk in row.contributors,
                can_open=found.may_open_with(row, user),
                created_at=row.created_at,
                updated_at=row.updated_at,
                frozen_at=row.frozen_at,
            )
            for row in found.versions
        ],
        facts=FACTS,
        can_manage=found.can_manage,
        has_conflict=found.has_conflict,
    )


def preview(found: Preview) -> s.ScholarshipRubricPreview:
    return s.ScholarshipRubricPreview(
        cohort=found.cohort,
        people=found.people,
        bands=[
            s.ScholarshipPreviewBand(
                band=row.band,
                people=row.people,
                eligible=row.outcomes[GateOutcome.ELIGIBLE],
                needs_verification=row.outcomes[GateOutcome.NEEDS_VERIFICATION],
                ineligible=row.outcomes[GateOutcome.INELIGIBLE],
                scores=row.scores,
            )
            for row in found.bands
        ],
        is_partial=found.is_partial,
    )


def amendment_receipt(row: RubricAmendmentRequest, status: int = 200) -> JsonResponse:
    return versioned_response(s.ScholarshipAmendmentReceipt.model_validate(row), row.version, status)


def amendment_list(found: Amendments, user: AppUser) -> s.ScholarshipAmendmentListResponse:
    return s.ScholarshipAmendmentListResponse(
        items=[
            s.ScholarshipAmendmentItem(
                id=row.pk,
                cycle_id=row.cycle_id,
                state=AmendmentState(row.state),
                version=row.version,
                base_version_number=row.base_version.version_number,
                gates=row.proposed_gates_ast_json,
                parameters=row.proposed_parameters_json,
                board_justification=row.board_justification,
                dpia_reference_code=row.dpia_reference_code,
                impact=s.ScholarshipAmendmentImpact(**row.impact_summary_json),
                proposed_by_name=person_name(row.proposed_by),
                proposed_at=row.proposed_at,
                approved_by_name=person_name(row.approved_by) if row.approved_by else "",
                approved_at=row.approved_at,
                can_approve=(
                    found.can_manage and row.state == AmendmentState.PROPOSED.value and row.proposed_by_id != user.pk
                ),
            )
            for row in found.items
        ],
        can_manage=found.can_manage,
        has_conflict=found.has_conflict,
    )


def _shortlist_item(row: ShortlistRow) -> s.ScholarshipShortlistItem:
    evaluation, details = row.evaluation, row.details
    return s.ScholarshipShortlistItem(
        application_id=evaluation.application_id,
        reference_code=evaluation.application.reference_code,
        graduate_name=row.graduate_name,
        outcome=GateOutcome(evaluation.gate_outcome),
        details_removed=details is None,
        reason_codes=details.reasons if details else [],
        total_score_bps=evaluation.total_score_bps,
        verified_parameter_count=evaluation.verified_parameter_count,
        parameter_scores=[s.ScholarshipParameterScore(**score) for score in details.scores] if details else [],
        rank=row.rank,
        submitted_at=evaluation.submitted_at,
        evaluated_at=evaluation.evaluated_at,
    )


def shortlist(found: Shortlist) -> s.ScholarshipShortlistResponse:
    return s.ScholarshipShortlistResponse(
        items=[_shortlist_item(row) for row in found.items],
        next_offset=found.next_offset,
        ranks_shown=found.ranks_shown,
        score_visibility_policy=found.visibility,
        awaiting_my_review=found.awaiting_my_review,
    )


def attestation_receipt(row: BeneficiaryFactAttestation, status: int = 200) -> JsonResponse:
    return respond(s.ScholarshipAttestationReceipt.model_validate(row), status)


def eligibility(found: EligibilitySummary) -> c.PortalScholarshipEligibilityResponse:
    return c.PortalScholarshipEligibilityResponse(
        evaluation_id=found.evaluation_id,
        outcome=found.outcome,
        details_removed=found.reasons is None,
        reasons=[FactCategory(reason) for reason in found.reasons or ()],
        criteria=[
            c.PortalScholarshipCriterion(category=FactCategory(name), weight_bps=weight)
            for name, weight in found.weights.items()
        ],
        evaluated_at=found.evaluated_at,
        can_contest=found.can_contest,
        contest=c.PortalScholarshipContest.model_validate(found.contest) if found.contest else None,
    )


def contest_receipt(row: EligibilityContestRequest, status: int = 200) -> JsonResponse:
    return versioned_response(c.ScholarshipContestReceipt.model_validate(row), row.version, status)


def contest_item(row: ContestRow) -> c.ScholarshipContestItem:
    contest = row.contest
    return c.ScholarshipContestItem(
        id=contest.pk,
        application_id=contest.application_id,
        state=ContestState(contest.state),
        due_on=contest.due_on,
        version=contest.version,
        reference_code=row.reference_code,
        cycle_label=row.cycle_label,
        graduate_name=row.graduate_name,
        outcome=row.outcome,
        details_removed=row.reasons is None,
        reasons=[FactCategory(reason) for reason in row.reasons or ()],
        statement=contest.sealed_applicant_statement,
        resolution_note=contest.sealed_resolution_note,
        submitted_at=contest.submitted_at,
        adjudicated_at=contest.adjudicated_at,
    )

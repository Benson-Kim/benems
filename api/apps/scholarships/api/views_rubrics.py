"""The rules of a cycle: drafting, trying out, opening with, amending, and the shortlist they lead to."""

from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse
from django.utils import timezone

from apps.identity.api.decorators import current_user
from apps.identity.api.endpoints import reads, writes
from apps.identity.api.routing import EndpointSpec, parse_body, parse_query, respond
from apps.identity.domain.policy import Action
from apps.platform.http.etag import if_match
from apps.platform.services.paging import Page
from apps.scholarships.api import presenters_rubrics as show
from apps.scholarships.api.common import STAFF_WRITES, TAG, rule_trials
from apps.scholarships.api.presenters import cycle_receipt
from apps.scholarships.api.schemas import rubrics as s
from apps.scholarships.api.schemas.cycles import ScholarshipCycleReceipt
from apps.scholarships.services import amendments, attestations, cohorts, replays, rubrics, shortlist


def _cycle_again(request: HttpRequest, cycle_id: uuid.UUID, /, **_: object) -> JsonResponse:
    return cycle_receipt(replays.cycle_again(current_user(request), cycle_id, now=timezone.now()))


def _rubric_again(request: HttpRequest, rubric_id: uuid.UUID, /, **_: object) -> JsonResponse:
    return show.rubric_receipt(replays.rubric_again(current_user(request), rubric_id, now=timezone.now()))


def _amendment_again(request: HttpRequest, amendment_id: uuid.UUID, /, **_: object) -> JsonResponse:
    return show.amendment_receipt(replays.amendment_again(current_user(request), amendment_id, now=timezone.now()))


def _attestation_again(request: HttpRequest, attestation_id: uuid.UUID, /, **_: object) -> JsonResponse:
    return show.attestation_receipt(
        replays.attestation_again(current_user(request), attestation_id, now=timezone.now())
    )


def _rules(body: s.ScholarshipRules) -> rubrics.Rules:
    return rubrics.Rules(body.gates, body.parameters)


@reads(
    Action.SCHOLARSHIP_VIEW,
    EndpointSpec(
        "listScholarshipRubrics",
        "Every version of a cycle's rules, newest first, and the facts rules may use.",
        TAG,
        s.ScholarshipRubricListResponse,
        errors=(404,),
    ),
    sensitive=False,
)
def list_rubrics(request: HttpRequest, cycle_id: uuid.UUID) -> JsonResponse:
    user = current_user(request)
    return respond(show.rubric_list(rubrics.list_rubrics(user, cycle_id, now=timezone.now()), user))


@writes(
    Action.SCHOLARSHIP_MANAGE,
    EndpointSpec(
        "createScholarshipRubric",
        "Draft the rules of a cycle that has not opened.",
        TAG,
        s.ScholarshipRubricReceipt,
        status=201,
        request=s.ScholarshipRubricWrite,
        errors=(404, 429),
    ),
    recall=_rubric_again,
    limit=STAFF_WRITES,
)
def create_rubric(request: HttpRequest, cycle_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.ScholarshipRubricWrite)
    rubric = rubrics.draft_rubric(
        current_user(request),
        cycle_id,
        _rules(body),
        dpia_reference_code=body.dpia_reference_code or "",
        now=timezone.now(),
    )
    return show.rubric_receipt(rubric, 201)


@writes(
    Action.SCHOLARSHIP_MANAGE,
    EndpointSpec(
        "updateScholarshipRubric",
        "Rewrite the draft of a cycle's rules. If-Match is the draft's version.",
        TAG,
        s.ScholarshipRubricReceipt,
        request=s.ScholarshipRubricWrite,
        errors=(404, 429),
    ),
    recall=_rubric_again,
    versioned=True,
    limit=STAFF_WRITES,
)
def update_rubric(request: HttpRequest, cycle_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.ScholarshipRubricWrite)
    rubric = rubrics.edit_draft(
        current_user(request),
        cycle_id,
        _rules(body),
        dpia_reference_code=body.dpia_reference_code or "",
        expected=if_match(request),
        now=timezone.now(),
    )
    return show.rubric_receipt(rubric)


@reads(
    Action.SCHOLARSHIP_MANAGE,
    EndpointSpec(
        "previewScholarshipRubric",
        "Try rules on a group of people, told only in counts of five or more.",
        TAG,
        s.ScholarshipRubricPreview,
        request=s.ScholarshipRules,
        errors=(404, 429),
    ),
    sensitive=False,
)
@rule_trials
def preview_rubric(request: HttpRequest, cycle_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.ScholarshipRules)
    found = cohorts.preview_rules(current_user(request), cycle_id, _rules(body), now=timezone.now())
    return respond(show.preview(found))


@writes(
    Action.SCHOLARSHIP_MANAGE,
    EndpointSpec(
        "openScholarshipCycle",
        "Open a cycle with rules the caller did not write.",
        TAG,
        ScholarshipCycleReceipt,
        request=s.ScholarshipCycleOpen,
        errors=(404, 429),
    ),
    recall=_cycle_again,
    versioned=True,
    step_up=True,
    limit=STAFF_WRITES,
)
def open_cycle(request: HttpRequest, cycle_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.ScholarshipCycleOpen)
    cycle = rubrics.open_cycle(
        current_user(request),
        cycle_id,
        rubric_id=body.rubric_id,
        rubric_version=body.rubric_version,
        expected=if_match(request),
        now=timezone.now(),
    )
    return cycle_receipt(cycle)


@reads(
    Action.SCHOLARSHIP_VIEW,
    EndpointSpec(
        "listScholarshipRubricAmendments",
        "Changes proposed to the rules of an open cycle, newest first.",
        TAG,
        s.ScholarshipAmendmentListResponse,
        errors=(404,),
    ),
    sensitive=False,
)
def list_amendments(request: HttpRequest, cycle_id: uuid.UUID) -> JsonResponse:
    user = current_user(request)
    return respond(show.amendment_list(amendments.list_amendments(user, cycle_id, now=timezone.now()), user))


@writes(
    Action.SCHOLARSHIP_MANAGE,
    EndpointSpec(
        "proposeScholarshipRubricAmendment",
        "Propose other rules for an open cycle. If-Match is the cycle's version.",
        TAG,
        s.ScholarshipAmendmentReceipt,
        status=201,
        request=s.ScholarshipAmendmentCreate,
        errors=(404, 429),
    ),
    recall=_amendment_again,
    versioned=True,
    step_up=True,
    limit=STAFF_WRITES,
)
def propose_amendment(request: HttpRequest, cycle_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.ScholarshipAmendmentCreate)
    row = amendments.propose_amendment(
        current_user(request),
        cycle_id,
        _rules(body),
        board_justification=body.board_justification,
        dpia_reference_code=body.dpia_reference_code,
        expected=if_match(request),
        now=timezone.now(),
    )
    return show.amendment_receipt(row, 201)


@writes(
    Action.SCHOLARSHIP_MANAGE,
    EndpointSpec(
        "approveScholarshipRubricAmendment",
        "Approve someone else's amendment and judge every application again.",
        TAG,
        s.ScholarshipAmendmentReceipt,
        errors=(404, 429),
    ),
    recall=_amendment_again,
    versioned=True,
    step_up=True,
    limit=STAFF_WRITES,
)
def approve_amendment(request: HttpRequest, cycle_id: uuid.UUID, amendment_id: uuid.UUID) -> JsonResponse:
    row = amendments.approve_amendment(
        current_user(request), cycle_id, amendment_id, expected=if_match(request), now=timezone.now()
    )
    return show.amendment_receipt(row)


@reads(
    Action.SCHOLARSHIP_VIEW,
    EndpointSpec(
        "getScholarshipShortlist",
        "The applications whose scores the caller may read, in order.",
        TAG,
        s.ScholarshipShortlistResponse,
        query=s.ScholarshipShortlistQuery,
        errors=(404, 428, 429),
    ),
)
def get_shortlist(request: HttpRequest, cycle_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, s.ScholarshipShortlistQuery)
    found = shortlist.list_shortlist(
        current_user(request), cycle_id, Page(query.offset, query.limit), now=timezone.now()
    )
    return respond(show.shortlist(found))


@writes(
    Action.SCHOLARSHIP_MANAGE,
    EndpointSpec(
        "attestScholarshipFact",
        "Vouch for a fact about a graduate that no record settles, or for what they said in a survey.",
        TAG,
        s.ScholarshipAttestationReceipt,
        status=201,
        request=s.ScholarshipAttestationCreate,
        errors=(404, 429),
    ),
    recall=_attestation_again,
    limit=STAFF_WRITES,
)
def attest_fact(request: HttpRequest, beneficiary_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.ScholarshipAttestationCreate)
    row = attestations.attest_fact(
        current_user(request),
        beneficiary_id,
        attestations.Attested(
            fact_key=body.fact_key,
            value=body.value,
            effective_on=body.effective_on,
            evidence_note=body.evidence_note,
            source_ref=body.source_ref,
            survey_submission_id=body.survey_submission_id,
        ),
        now=timezone.now(),
    )
    return show.attestation_receipt(row, 201)
